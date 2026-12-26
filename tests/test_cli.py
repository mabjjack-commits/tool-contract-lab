"""Exercise actual processes with files, stdout, stderr and CI exit codes."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V1 = ROOT / "examples/v1.json"
V2 = ROOT / "examples/v2.json"
UNKNOWN = ROOT / "examples/unknown.json"
CASES = ROOT / "examples/cases.json"
SEEDS = ROOT / "examples/seeds.json"


class CommandTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.file = Path(directory.name) / "input.json"

    def run_cli(self, *args, code=0):
        result = subprocess.run([sys.executable, "-B", "-m", "tool_contract_lab", *args],
                                cwd=ROOT, capture_output=True, timeout=10, encoding="utf8")
        self.assertEqual(result.returncode, code, result.stderr + result.stdout[:500])
        self.assertNotIn("Traceback", result.stderr)
        return result

    def report(self, *args, code=0):
        result = self.run_cli(*args, "--json", code=code)
        self.assertEqual(result.stderr, "")
        data = json.loads(result.stdout)
        self.assertEqual(data["format"], "tool-report/v1")
        self.assertEqual(data["exit"], code)
        return data

    def test_human(self):
        self.assertIn("PASS", self.run_cli("check", V1, CASES).stdout)
        text = self.run_cli("diff", V1, V2, CASES, code=1).stdout
        self.assertIn('candidate maximum "/cells"', text)
        self.assertIn("tray.plan.output new_to_old", text)

    def test_report(self):
        data = self.report("diff", V1, V2, CASES, code=1)
        self.assertEqual(data["summary"], dict(cases=8, baseline_mismatches=0,
                         broken=3, newly_accepted=1, potential=4, unknown_cases=0,
                         unsupported=0))
        self.assertEqual(data["cases"][3]["findings"], ["newly_accepted"])
        self.assertEqual(data["cases"][-1]["candidate"]["issues"][0]["path"], "/rows/1")
        self.assertNotIn("value", data["cases"][0])

    def test_gate_requires_samples(self):
        self.assertEqual(self.report("diff", V1, V2, code=1)["summary"]["cases"], 0)
        self.report("diff", V1, V2, "--gate", "observed", code=2)
        self.report("diff", V1, V2, SEEDS, "--gate", "observed")
        self.report("diff", V1, V2, CASES, "--gate", "observed", code=1)
        self.report("diff", V1, V1)

    def test_unknown_beats_pass_or_fail(self):
        data = self.report("diff", UNKNOWN, V2, CASES, "--gate", "observed", code=2)
        self.assertEqual(data["result"], "unknown")
        self.assertEqual(data["summary"]["unknown_cases"], 5)
        self.assertEqual(data["summary"]["broken"], 1)
        self.assertEqual(data["unsupported"][0]["source"], "baseline")
        self.assertFalse(any(r["side"] == "input" for r in data["potential"]))
        self.report("diff", UNKNOWN, UNKNOWN, code=2)

    def test_bad_baseline_fails_even_if_candidate_now_accepts(self):
        row = json.loads(CASES.read_text(encoding="utf8"))[3]
        row.pop("expect")
        self.file.write_text(json.dumps([row]), encoding="utf8")
        self.report("check", V1, self.file, code=1)
        data = self.report("diff", V1, V2, self.file, "--gate", "observed", code=1)
        self.assertEqual(data["summary"]["baseline_mismatches"], 1)

    def test_errors(self):
        for args, source, code in [
            (("check", V1, self.file), "cases", "io"),
            (("check", CASES, V1), "baseline", "envelope"),
            (("diff", V1, CASES), "candidate", "envelope"),
            (("check", V1), None, "usage"),
        ]:
            data = self.report(*args, code=2)
            self.assertEqual(data["error"].get("source"), source)
            self.assertEqual(data["error"]["code"], code)
        self.file.write_bytes(b'[{"id":1,"id":2}]')
        data = self.report("check", V1, self.file, code=2)
        self.assertEqual(data["error"]["code"], "duplicate_key")

    def test_stable_across_spelling_and_path(self):
        original = self.report("diff", V1, V2, CASES, code=1)
        text = json.dumps(json.loads(V1.read_text()), sort_keys=True).replace("24", "24.0")
        self.file.write_text(text)
        repeated = self.report("diff", self.file, V2, CASES, code=1)
        self.assertEqual(original, repeated)
        self.assertRegex(original["fingerprint"], r"^[a-f0-9]{64}$")

    def test_terminal_safety(self):
        row = json.loads(SEEDS.read_text())[0]
        row["value"]["\n\u001b\u202e"] = "PRIVATE-VALUE"
        self.file.write_text(json.dumps([row]))
        text = self.run_cli("check", V1, self.file, code=1).stdout
        self.assertNotIn("PRIVATE-VALUE", text)
        self.assertNotIn("\x1b", text)
        self.assertIn("\\u202e", text)

    def test_coverage_is_positive_only(self):
        row = json.loads(CASES.read_text(encoding="utf8"))[3]
        self.file.write_text(json.dumps([row]))
        data = self.report("check", V1, self.file)
        self.assertEqual(len(data["without_positive"]), 2)
        self.assertFalse(self.report("check", V1, SEEDS)["without_positive"])

    def test_probe_roundtrip(self):
        first = self.run_cli("probe", V1, SEEDS).stdout
        second = self.run_cli("probe", V1, SEEDS).stdout
        self.assertEqual(first, second)
        self.file.write_text(first)
        data = self.report("check", V1, self.file)
        self.assertEqual(data["summary"]["cases"], 28)
        self.report("diff", V1, V2, self.file, "--gate", "observed", code=1)

    def test_probe_errors_have_no_payload(self):
        for args in [(V1, CASES), (UNKNOWN, SEEDS), (V1, self.file)]:
            result = self.run_cli("probe", *args, code=2)
            self.assertEqual(result.stdout, "")
            self.assertIn("ERROR", result.stderr)
