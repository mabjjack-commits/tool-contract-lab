"""Run the snapshot and negative controls, outside default test discovery."""

from decimal import Decimal
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("comparison", HERE / "compare.py")
comparison = importlib.util.module_from_spec(spec)
spec.loader.exec_module(comparison)


class ReferenceTests(unittest.TestCase):
    def test_real_comparison_matches_saved_result(self):
        proc = subprocess.run([sys.executable, "-IB", HERE / "compare.py"],
                              capture_output=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(proc.stdout.decode("ascii").splitlines(),
                         (HERE / "result.json").read_text("ascii").splitlines())

    def test_argument_not_accepted_as_schema_or_program(self):
        proc = subprocess.run([sys.executable, "-IB", HERE / "compare.py", "unexpected"],
                              capture_output=True, timeout=10)
        self.assertEqual((proc.returncode, proc.stdout), (1, b""))
        self.assertIn(b"no arguments expected", proc.stderr)

    def test_integer_conversion_preserves_fraction_and_extremes(self):
        a, b, c, d = comparison.exact("[1e999, 1e-999, 1.0000000000000000000000000001, -0.0]")
        self.assertIs(type(a), int)
        self.assertEqual(a, 10**999)
        self.assertEqual(b, Decimal("1e-999"))
        self.assertIs(type(c), Decimal)
        self.assertGreater(c, 1)
        self.assertIs(type(d), int)
        self.assertEqual(d, 0)

    def test_reject_ambiguous_and_unbounded_fixture_numbers(self):
        for raw in ('{"n":1,"n":2}', "Infinity", "NaN", "-Infinity", "1e999999", "2" * 129):
            with self.subTest(raw=raw), self.assertRaises(comparison.Failure):
                comparison.exact(raw)

    def test_converted_schema_cannot_swap_number_for_boolean(self):
        self.assertFalse(comparison.identical({"enum": [1]}, {"enum": [True]}))

    def test_wrong_label_fails_independently_of_cli(self):
        from jsonschema import Draft202012Validator

        bad = {"wrong": {"schema": '{"type":"integer"}', "valid": ["false"], "invalid": ["0"]}}
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            path = work / "outputs.json"
            path.write_text(comparison.OUTPUTS, encoding="ascii")
            with self.assertRaisesRegex(comparison.Failure, "reference verdict"):
                comparison.shared_cases(work, Draft202012Validator, bad, path)

    def test_missing_unknown_and_relabelled_cases_fail(self):
        report = dict(format="tool-report/v1", exit=0, summary={"baseline_mismatches": 0},
                      unsupported=[])
        with tempfile.TemporaryDirectory() as folder:
            for cases in ([], [{"id": "other", "baseline": {"status": "valid"}}],
                          [{"id": "n", "baseline": {"status": "unknown"}}],
                          [{"id": "n", "baseline": {"status": "invalid"}}]):
                payload = json.dumps(dict(report, cases=cases)).encode()
                fake = subprocess.CompletedProcess([], 0, payload, b"")
                with self.subTest(cases=cases), patch.object(comparison, "cli", return_value=fake):
                    with self.assertRaises(comparison.Failure):
                        comparison.check(Path(folder), "case", {"n": ("1", True)}, False)

    def test_rejection_cannot_also_emit_contract(self):
        proc = subprocess.CompletedProcess([], 2, b"{}", b"")
        with self.assertRaisesRegex(comparison.Failure, "rejection streams"):
            comparison.reject(proc, "schema", "case")


if __name__ == "__main__":
    unittest.main()
