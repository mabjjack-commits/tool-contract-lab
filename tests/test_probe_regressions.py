"""Channel contracts and single-constraint probes, including empty witnesses."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tool_contract_lab.data import Budget, Problem, decode
from tool_contract_lab.probe import Coverage, generate
from tool_contract_lab.schema import contract
from tool_contract_lab.validate import evaluate, issues

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "examples" / "v1.json"
CASES = ROOT / "examples" / "cases.json"
SEEDS = ROOT / "examples" / "seeds.json"
UNKNOWN = ROOT / "examples" / "unknown.json"


def declaration(schema):
    return {"format": "tool-contract/v1", "tools": {"t": {
        "input": schema, "output": {"type": "null"}}}}


def seed(value):
    return {"id": "one", "tool": "t", "side": "input", "value": value}


def parsed(value):
    return decode(json.dumps(value).encode())


def command(*args, code=0):
    process = subprocess.run([sys.executable, "-B", "-m", "tool_contract_lab", *args],
                             cwd=ROOT, capture_output=True, encoding="utf8", timeout=10)
    if process.returncode != code or "Traceback" in process.stderr:
        raise AssertionError((args, process.returncode, process.stdout[:250], process.stderr[:250]))
    return process.stdout, process.stderr


class TestStreams(unittest.TestCase):
    def test_probe_parse_failure(self):
        for args in [(), (OLD,), (OLD, SEEDS, "--json"), (OLD, SEEDS, "extra"),
                     ("--coverage",), ("--bad", OLD, SEEDS)]:
            with self.subTest(args=args):
                out, err = command("probe", *args, code=2)
                self.assertEqual(out, "")
                self.assertIn("ERROR cli usage", err)

    def test_probe_generation_failure(self):
        for data in (CASES, OLD):
            out, err = command("probe", OLD, data, "--coverage", code=2)
            self.assertEqual(out, "")
            self.assertIn("ERROR", err)
            self.assertNotIn("tool-probe/v1", err)
        out, err = command("probe", UNKNOWN, SEEDS, "--coverage", code=2)
        self.assertEqual(out, "")
        self.assertIn("unsupported", err)

    def test_success_stdout_unchanged_by_coverage_flag(self):
        plain, stderr = command("probe", OLD, SEEDS)
        covered, audit = command("probe", OLD, SEEDS, "--coverage")
        self.assertEqual(plain, covered)
        self.assertEqual(stderr, "")
        self.assertEqual(len(json.loads(plain)), 28)
        report = json.loads(audit)
        self.assertEqual(report["format"], "tool-probe/v1")
        self.assertFalse(report["exhaustive"])
        self.assertIn(dict(seed="ready", path="/properties/rows/maxItems",
                           reason="seed_below_maximum"), report["skipped"])

    def test_other_modes_keep_their_streams(self):
        for mode in ("check", "diff"):
            stdout, stderr = command(mode, "--json", code=2)
            self.assertEqual(stderr, "")
            self.assertEqual(json.loads(stdout)["error"]["code"], "usage")
            stdout, stderr = command(mode, OLD, code=2)
            self.assertEqual(stderr, "")
            self.assertIn("ERROR cli usage", stdout)
        stdout, stderr = command("import", code=2)
        self.assertEqual(stdout, "")
        self.assertEqual(json.loads(stderr)["error"]["code"], "usage")
        for mode in ("check", "diff", "probe", "import"):
            stdout, stderr = command(mode, "--help")
            self.assertTrue(stdout)
            self.assertEqual(stderr, "")


class TestProbeIsolation(unittest.TestCase):
    def probes(self, schema, value):
        spec = contract(parsed(declaration(schema)))
        coverage = Coverage()
        rows = decode(generate(spec, [parsed(seed(value))], coverage).encode())
        for row in rows:
            found = list(issues(spec.tools["t"]["input"], row["value"], Budget()))
            self.assertEqual(len(found), int(row["expect"] == "invalid"), (row, found))
        return rows, coverage.report()

    def test_length_relaxation_real_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            old, new, seeds, generated = [Path(folder) / name for name in
                                          ("old", "new", "seeds", "cases")]
            for path, n in ((old, 1), (new, 2)):
                shape = dict(type="array", maxItems=n, items={"type": "integer"})
                path.write_text(json.dumps(declaration(shape)))
            seeds.write_text(json.dumps([seed([7])]))
            payload, errors = command("probe", old, seeds)
            self.assertEqual(errors, "")
            rows = json.loads(payload)
            self.assertIn([7, 7], [r["value"] for r in rows])
            self.assertNotIn([7, None], [r["value"] for r in rows])
            generated.write_text(payload)
            command("check", old, generated)
            for flags in ([], ["--gate", "observed"]):
                out, err = command("diff", old, new, generated, "--json", *flags, code=1)
                self.assertEqual(err, "")
                result = json.loads(out)
                self.assertEqual(result["summary"]["newly_accepted"], 1)
                self.assertEqual(result["summary"]["potential"], 0)
                changed, = [r for r in result["cases"] if r["findings"]]
                self.assertEqual(changed["baseline"]["issues"][0]["code"], "maxItems")
                self.assertEqual(changed["candidate"]["status"], "valid")
            # Frozen files from older generators must retain their actual semantics.
            generated.write_text(json.dumps([dict(seed([7, None]), expect="invalid")]))
            command("diff", old, new, generated, "--gate", "observed")

    def test_valid_first_element_is_reused(self):
        for item, value in [
            ({"type": "string", "minLength": 2}, "ab"),
            ({"type": "integer", "minimum": 1}, 7),
            ({"type": "number", "enum": [1.5, 2]}, 1.5),
            ({"type": "boolean"}, False),
            ({"type": "null"}, None),
            ({"type": "array", "items": {"type": "string"}, "minItems": 1}, ["a"]),
            ({"type": "object", "properties": {"n": {"type": "integer"}},
              "required": ["n"], "additionalProperties": False}, {"n": 1}),
        ]:
            with self.subTest(value=value):
                spec = dict(type="array", items=item, minItems=1, maxItems=1)
                rows, report = self.probes(spec, [value])
                extension, = [r for r in rows if r["id"].endswith("-long")]
                self.assertEqual(extension["value"], [value, value])
                relaxed = contract(parsed(declaration(dict(spec, maxItems=2))))
                self.assertEqual(evaluate(relaxed, extension, Budget())["status"], "valid")
                self.assertFalse(report["exhaustive"])

    def test_empty_array_without_witness(self):
        schema = dict(type="array", items={"type": "object"}, maxItems=0)
        rows, report = self.probes(schema, [])
        self.assertFalse(any(r["id"].endswith("-long") for r in rows))
        self.assertIn(dict(seed="one", path="/maxItems", reason="no_item_witness"),
                      report["skipped"])
        rows, _ = self.probes(dict(schema, items={"type": "null"}), [])
        self.assertIn([None], [r["value"] for r in rows])

    def test_enum_bound_intersections(self):
        for t, enum, val, low, high in [
            ("integer", [1, 2, 4, 6], 2, "minimum", "maximum"),
            ("string", ["", "ab", "abcde"], "ab", "minLength", "maxLength"),
        ]:
            spec = {"type": t, "enum": enum, low: 2, high: 4}
            rows, _ = self.probes(spec, val)
            self.assertEqual(len(rows), 4)
            for row in rows:
                if row["id"].endswith("outside-enum"):
                    self.assertNotIn(row["value"], enum)
                elif row["id"].endswith("-outside"):
                    self.assertIn(row["value"], enum)

    def test_enum_without_independent_witness(self):
        spec = dict(type="integer", enum=[1], minimum=1, maximum=1)
        rows, report = self.probes(spec, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(report["skipped_count"], 3)
        for t, allowed, seed_value in [
            ("null", [None], None), ("boolean", [False, True], True),
            ("string", [""], ""),
        ]:
            shape = dict(type=t, enum=allowed)
            if t == "string":
                shape["maxLength"] = 0
            rows, _ = self.probes(shape, seed_value)
            self.assertEqual(len(rows), 1)

    def test_skip_details_are_bounded_and_pointers_escaped(self):
        shape = dict(type="object", properties={f"a~/{i}": {"type": "null"}
                                                 for i in range(60)})
        _, report = self.probes(shape, {})
        self.assertTrue(report["more"])
        self.assertEqual(report["skipped_count"], 60)
        self.assertEqual(len(report["skipped"]), 32)
        self.assertEqual(report["skipped"][0]["path"], "/properties/a~0~10")

    def test_large_witness_remains_bounded(self):
        spec = contract(parsed(declaration(dict(type="array", maxItems=1,
                                                items={"type": "object"}))))
        data = parsed(seed([{str(i): "z" * 7900 for i in range(24)}]))
        with self.assertRaises(Problem) as e:
            generate(spec, [data])
        self.assertEqual(e.exception.detail["code"], "size_limit")

    def test_probes_do_not_consult_validator_for_mutations(self):
        shape = dict(type="array", items={"type": "integer", "enum": [7]}, maxItems=1)
        with patch("tool_contract_lab.probe.evaluate", wraps=evaluate) as mock:
            self.probes(shape, [7])
            self.assertEqual(mock.call_count, 1)
