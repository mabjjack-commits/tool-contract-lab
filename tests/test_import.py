"""Exercise the importer through the user-facing process and its emitted files."""

import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from tool_contract_lab.data import Problem, decode, fingerprint
from tool_contract_lab.importer import convert

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "import"
OUTPUTS = DEMO / "outputs.json"
OBJECT = {"type": "object"}
RESULT = {"type": "boolean"}


def cli(*args):
    return subprocess.run([sys.executable, "-B", "-m", "tool_contract_lab", *args],
                          cwd=ROOT, capture_output=True, timeout=10, encoding="utf-8")


def write(path, data):
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


class TestImport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.infile = self.tmp / "decl.json"
        self.outfile = self.tmp / "outputs.json"
        self.artifact = self.tmp / "contract.json"

    def invoke(self, *args, error=None):
        result = cli("import", *args)
        self.assertEqual(result.returncode, 2 if error else 0, result.stderr)
        audit = json.loads(result.stderr)
        self.assertEqual(audit["format"], "tool-import/v1")
        if error:
            self.assertEqual(result.stdout, "")
            self.assertEqual(audit["result"], "error")
            self.assertEqual(audit["error"]["code"], error, audit)
            return audit["error"]
        data = decode(result.stdout.encode())
        self.assertEqual(audit["fingerprint"], fingerprint(data))
        self.assertEqual(audit["result"], "converted")
        self.assertEqual(audit["scope"], "declared_schemas_only")
        self.artifact.write_text(result.stdout, encoding="ascii")
        return result.stdout, audit

    def standalone(self, schema, error=None, output=RESULT):
        return self.invoke("schema", write(self.infile, schema), "--name", "x",
                           "--outputs", write(self.outfile, {"x": output}), error=error)

    def test_conversions_identical(self):
        result = []
        for mode, file in [("openai-chat", "chat"), ("openai-responses", "responses"),
                           ("anthropic", "anthropic"), ("schema", "schema")]:
            extra = ["--name", "reel_cut"] if mode == "schema" else []
            raw, audit = self.invoke(mode, DEMO / (file + ".json"), "--outputs", OUTPUTS, *extra)
            self.assertEqual(audit["provider"], mode)
            self.assertTrue(audit["omitted_annotations"]["declarations"])
            result.append(raw)
        self.assertEqual(len(set(result)), 1)
        spec = json.loads((DEMO / "schema.json").read_text())
        del spec["properties"]["length_mm"]["description"]
        tool = json.loads(result[0])["tools"]["reel_cut"]
        self.assertEqual(tool["input"], spec)
        self.assertEqual(tool["output"], json.loads(OUTPUTS.read_text())["reel_cut"])

    def test_through_check_probe_and_diff(self):
        self.invoke("openai-chat", DEMO / "chat.json", "--outputs", OUTPUTS)
        base = self.artifact.rename(self.tmp / "base.json")
        self.invoke("anthropic", DEMO / "revised.json", "--outputs", OUTPUTS)
        examples = DEMO / "cases.json"
        check = cli("check", base, examples, "--json")
        self.assertEqual(check.returncode, 0)
        verdicts = json.loads(check.stdout)["cases"]
        self.assertEqual([c["baseline"]["status"] for c in verdicts],
                         ["valid", "invalid", "valid", "invalid"])
        probe = cli("probe", base, DEMO / "seeds.json")
        self.assertEqual(probe.returncode, 0, probe.stderr)
        self.assertEqual(len(json.loads(probe.stdout)), 26)
        path = write(self.tmp / "generated.json", probe.stdout.encode())
        self.assertEqual(cli("check", base, path).returncode, 0)
        for suite in (path, examples):
            diff = cli("diff", base, self.artifact, suite, "--json")
            self.assertEqual(diff.returncode, 1)
            report = json.loads(diff.stdout)
            self.assertGreater(report["summary"]["broken"], 0)
            self.assertEqual(report["summary"]["potential"], 1)
        self.assertEqual(report["summary"]["newly_accepted"], 1)

    def test_no_missing_or_unmatched_outputs(self):
        self.invoke("anthropic", DEMO / "anthropic.json", error="missing_output")
        pair = [{"name": name, "input_schema": OBJECT} for name in ("a", "b")]
        write(self.infile, pair)
        for output, code, path in [
            ({"a": RESULT}, "missing_output", "/b"),
            ({"a": RESULT, "b": RESULT, "extra": RESULT}, "extra_output", "/extra"),
            ([], "output_map", ""),
            ({"a": RESULT, "b": None}, "schema", "/b"),
            ({"a": RESULT, "b": {}}, "unsupported_schema", "/b/type"),
        ]:
            with self.subTest(code=code):
                e = self.invoke("anthropic", self.infile, "--outputs",
                                write(self.outfile, output), error=code)
                self.assertEqual((e["source"], e["path"]), ("outputs", path))

    def test_output_constraints_preserved(self):
        raw, audit = self.standalone({"type": "null"}, output={
            "type": "string", "title": "Status", "enum": ["active", "retired"]})
        self.assertEqual(json.loads(raw)["tools"]["x"]["output"],
                         {"type": "string", "enum": ["active", "retired"]})
        self.assertEqual(audit["omitted_annotations"]["outputs"], ["/x/title"])
        err = self.standalone(OBJECT, "unsupported_schema",
                              output={"type": "integer", "multipleOf": 3})
        self.assertEqual(err["path"], "/x/multipleOf")
        self.assertEqual(err["source"], "outputs")

    def test_names_are_not_keywords(self):
        names = ["title", "description", "$ref", "type", "oneOf", "a~/🌱", ""]
        properties = {key: {"type": "string", "minLength": 1} for key in names}
        schema = dict(type="object", properties=properties, required=names)
        self.assertEqual(json.loads(self.standalone(schema)[0])["tools"]["x"]["input"], schema)
        properties["a~/🌱"]["pattern"] = "."
        error = self.standalone(schema, "unsupported_schema")
        self.assertEqual(error["path"], "/properties/a~0~1🌱/pattern")

    def test_explicit_source_format(self):
        for mode, file, code in [
            ("openai-chat", "responses", "missing_field"),
            ("anthropic", "chat", "missing_field"),
            ("openai-responses", "anthropic", "missing_field"),
            ("schema", "schema", "usage"),
        ]:
            self.invoke(mode, DEMO / (file + ".json"), "--outputs", OUTPUTS, error=code)
        self.invoke("anthropic", DEMO / "anthropic.json", "--name", "x", error="usage")
        self.invoke("anthropic", DEMO / "anthropic.json", "--outputs", OUTPUTS,
                    "--outputs", OUTPUTS, error="usage")
        self.invoke("other", self.infile, error="usage")

    def test_provider_boundaries(self):
        declarations = [
            ([], "tool_count"), ({"tools": {}}, "tool_count"),
            ({"tools": [], "model": "none"}, "unsupported_field"),
            ({"name": "x", "input_schema": {"type": "string"}}, "input_root"),
            ({"name": "x", "description": False, "input_schema": OBJECT}, "annotation"),
            ({"name": "x", "strict": 0, "input_schema": OBJECT}, "strict_flag"),
            ({"name": "a.b", "input_schema": OBJECT}, "identifier"),
            ({"name": "x", "input_schema": OBJECT, "output_schema": RESULT},
             "unsupported_field"),
            ({"name": "x", "input_schema": OBJECT, "command": "ignored"},
             "unsupported_field"),
            ({"name": "x", "input_schema": OBJECT, "cache_control": {}},
             "unsupported_field"),
        ]
        for decl, code in declarations:
            with self.subTest(decl=decl):
                self.invoke("anthropic", write(self.infile, decl), error=code)
        self.invoke("openai-chat", write(self.infile, {"type": "custom", "function": {}}),
                    error="tool_type")
        self.invoke("openai-responses", write(self.infile, {"type": "function", "name": "x"}),
                    error="missing_field")

    def test_no_implicit_normalization(self):
        tool = dict(name="x", type="function", parameters=OBJECT)
        outputs = write(self.outfile, {"x": RESULT})
        err = self.invoke("openai-responses", write(self.infile, tool),
                          "--outputs", outputs, error="implicit_strict")
        self.assertEqual(err["path"], "/parameters/additionalProperties")
        tool["strict"] = False
        raw, audit = self.invoke("openai-responses", write(self.infile, tool), "--outputs", outputs)
        self.assertIs(audit["tools"]["x"]["strict"], False)
        self.assertEqual(json.loads(raw)["tools"]["x"]["input"], OBJECT)
        tool.update(strict=True, parameters=dict(type="object", additionalProperties=False,
                   properties={"box": {"type": "array", "items": OBJECT}}))
        error = self.invoke("openai-responses", write(self.infile, tool), error="strict_shape")
        self.assertEqual(error["path"], "/parameters/required")
        tool["parameters"]["required"] = ["box"]
        error = self.invoke("openai-responses", write(self.infile, tool), error="strict_shape")
        self.assertEqual(error["path"], "/parameters/properties/box/items/additionalProperties")

    def test_unsupported_rules(self):
        for node, path in [
            ({"type": "object", "oneOf": [OBJECT]}, "/oneOf"),
            ({"anyOf": [OBJECT]}, "/anyOf"), ({"$ref": "#/a"}, "/$ref"),
            ({"type": "string", "format": "email"}, "/format"),
            ({"type": "string", "default": "x"}, "/default"),
            ({"type": "array", "items": {"type": ["number", "null"]}}, "/items/type"),
            ({"type": "object", "additionalProperties": OBJECT}, "/additionalProperties"),
            (False, ""), ({"type": "array"}, "/items"),
        ]:
            with self.subTest(node=node):
                error = self.standalone(node, "unsupported_schema")
                self.assertEqual(error["path"], path)

    def test_no_external_resolution_or_execution(self):
        write(self.outfile, {"x": RESULT})
        for ref in ["file:///never-open", "https://example.invalid/schema", "#/x"]:
            write(self.infile, {"type": "object", "$ref": ref})
            with patch("builtins.open", wraps=open) as opened, \
                    patch("socket.socket", side_effect=AssertionError), \
                    patch("subprocess.Popen", side_effect=AssertionError), \
                    self.assertRaises(Problem):
                convert("schema", self.infile, self.outfile, "x")
            self.assertEqual(opened.call_count, 1)
            self.assertEqual(opened.call_args.args[0], self.infile)
        self.standalone({"type": "boolean", "command": "ignored"}, "unsupported_schema")

    def test_all_or_nothing(self):
        good = dict(name="x", input_schema=OBJECT)
        pair = {"tools": [good, good]}
        err = self.invoke("anthropic", write(self.infile, pair), error="duplicate_tool")
        self.assertEqual(err["path"], "/tools/1/name")
        pair["tools"][1] = dict(name="y", input_schema={"type": "object", "not": OBJECT})
        err = self.invoke("anthropic", write(self.infile, pair), error="unsupported_schema")
        self.assertEqual(err["path"], "/tools/1/input_schema/not")

    def test_malicious_json(self):
        for raw, code in [(b'{"type":"number","\\u0074ype":"string"}', "duplicate_key"),
                          (b'{"type":"number","minimum":NaN}', "nonfinite"),
                          (b'{"title":"\\ud800"}', "unicode"),
                          (b'[' * 49 + b']' * 49, "depth_limit"),
                          (b' ' * 524289, "size_limit")]:
            self.assertEqual(self.standalone(raw, code)["source"], "declarations")
        err = self.invoke("schema", write(self.infile, OBJECT), "--name", "x",
                          "--outputs", write(self.outfile, b'{"x":{},"x":{}}'),
                          error="duplicate_key")
        self.assertEqual(err["source"], "outputs")

    def test_tool_limit_and_order(self):
        rows = [dict(name=f"x{i}", input_schema=OBJECT) for i in range(64)]
        outputs = write(self.outfile, {r["name"]: RESULT for r in rows})
        ordered, _ = self.invoke("anthropic", write(self.infile, rows), "--outputs", outputs)
        reverse, _ = self.invoke("anthropic", write(self.infile, rows[::-1]), "--outputs", outputs)
        self.assertEqual(ordered, reverse)
        self.invoke("anthropic", write(self.infile, rows + [rows[0]]), error="tool_count")

    def test_combined_resource_limits(self):
        leaf = {"type": "string", "enum": ["x" * 8000 + str(i) for i in range(36)]}
        self.assertEqual(self.standalone(leaf, "size_limit", output=leaf)["source"], "contract")
        nested = {"type": "string"}
        for _ in range(16):
            nested = {"type": "array", "items": nested}
        self.standalone(nested, "schema_depth")
        many = dict(type="object", properties={str(i): dict(type="object", properties={
            str(j): {"type": "string", "title": "label"} for j in range(10)
        }) for i in range(30)})
        self.standalone(many, "annotation_limit")

    def test_annotation_changes_affect_only_audit(self):
        decl = dict(name="x", input_schema=OBJECT, description="first", strict=False)
        write(self.outfile, {"x": RESULT})
        first, a = self.invoke("anthropic", write(self.infile, decl), "--outputs", self.outfile)
        decl.update(description="second", strict=True)
        second, b = self.invoke("anthropic", write(self.infile, decl), "--outputs", self.outfile)
        self.assertEqual(first, second)
        self.assertEqual(a["fingerprint"], b["fingerprint"])
        self.assertNotEqual(a["inputs"]["declarations"], b["inputs"]["declarations"])
        self.assertEqual(a["inputs"]["outputs"], b["inputs"]["outputs"])
        self.assertNotIn("second", json.dumps(b))
        self.assertIs(b["tools"]["x"]["strict"], True)

    def test_audit_expansion_is_bounded(self):
        leaf = {"type": "string", "title": "annotation"}
        node = {"type": "object", "properties": {str(i): leaf for i in range(64)}}
        for _ in range(12):
            node = {"type": "object", "properties": {"🌱" * 128: node}}
        error = self.standalone(node, "report_limit")
        self.assertEqual(error["source"], "audit")

    def test_precision_and_stability(self):
        raw = b'{"type":"number","minimum":0.123456789012345678901234567890123,"maximum":10e999}'
        artifact, _ = self.standalone(raw)
        self.assertEqual(decode(artifact.encode())["tools"]["x"]["input"], decode(raw))
        self.assertEqual(decode(artifact.encode())["tools"]["x"]["input"]["maximum"],
                         Decimal("1e1000"))
        a, _ = self.standalone(b'{"type":"number","minimum":10.0}')
        b, _ = self.standalone(b'{ "minimum":1e1,"type":"number"}')
        self.assertEqual(a, b)
