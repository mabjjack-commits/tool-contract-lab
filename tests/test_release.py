"""Regression tests for option precedence and the source distribution."""

import configparser
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD = "examples/v1.json"
NEW = "examples/v2.json"
SEEDS = "examples/seeds.json"
DIFF = ("diff", OLD, NEW, SEEDS)
SCHEMA = ("import", "schema", "examples/import/schema.json")
OUTPUTS = "examples/import/outputs.json"


def cli(*args):
    return subprocess.run([sys.executable, "-Bm", "tool_contract_lab", *args],
                          cwd=ROOT, capture_output=True, encoding="utf8", timeout=10)


class OptionTests(unittest.TestCase):
    def reject(self, *args):
        with self.subTest(argv=args):
            p = cli(*args)
            self.assertEqual((p.returncode, p.stdout), (2, ""))
            self.assertNotIn("Traceback", p.stderr)
            if args[0] == "import" or "--json" in args:
                error = json.loads(p.stderr)
                self.assertEqual(error["result"], "error")
                self.assertEqual(error["error"]["code"], "usage")
                self.assertNotIn("summary", error)
            else:
                self.assertIn("ERROR cli usage", p.stderr)

    def test_gate_cannot_be_overridden_in_either_order(self):
        for a, b in (("strict", "observed"), ("observed", "strict"),
                     ("strict", "strict"), ("observed", "observed")):
            self.reject(*DIFF, "--gate", a, "--gate", b)
            self.reject(*DIFF, "--gate=" + a, "--gate=" + b, "--json")
            self.reject("diff", "--gate=" + a, OLD, NEW, SEEDS, "--json", "--gate", b)

    def test_malformed_gate_does_not_read_input(self):
        for flags in (("--gate",), ("--gate=",), ("--gate=other",),
                      ("--gate=strict", "--gat=observed"), ("--g", "observed"),
                      ("--gate", "strict", "--gate=observed")):
            self.reject("diff", "missing-a", "missing-b", "--json", *flags)
        self.reject("check", OLD, SEEDS, "--gate=observed")

    def test_one_gate_keeps_verdict_and_fingerprint(self):
        for gate, code in (("strict", 1), ("observed", 0)):
            split = cli(*DIFF, "--gate", gate, "--json")
            joined = cli("diff", "--gate=" + gate, OLD, NEW, SEEDS, "--json")
            self.assertEqual((split.returncode, joined.returncode), (code, code))
            self.assertEqual((split.stderr, joined.stderr), ("", ""))
            self.assertEqual(split.stdout, joined.stdout)
            report = json.loads(split.stdout)
            self.assertEqual(report["gate"], gate)
            self.assertEqual(report["format"], "tool-report/v1")
            self.assertEqual(report["summary"]["potential"], 4)
            if gate == "strict":
                self.assertEqual(cli(*DIFF, "--json").stdout, split.stdout)

    def test_import_value_options_once_only(self):
        self.reject(*SCHEMA, "--name=reel_cut", "--name", "other", "--outputs", OUTPUTS)
        self.reject(*SCHEMA, "--name=", "--name=reel_cut", "--outputs=" + OUTPUTS)
        self.reject(*SCHEMA, "--name=reel_cut", "--outputs", OUTPUTS, "--outputs=" + OUTPUTS)
        self.reject(*SCHEMA, "--na=reel_cut", "--outputs=" + OUTPUTS)
        self.reject(*SCHEMA, "--name=reel_cut", "--out", OUTPUTS)
        p = cli(*SCHEMA, "--name=reel_cut", "--outputs=" + OUTPUTS)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["format"], "tool-contract/v1")
        self.assertEqual(json.loads(p.stderr)["format"], "tool-import/v1")

    def test_switches_once_and_no_abbreviations(self):
        for args in (("check", OLD, SEEDS), DIFF):
            self.reject(*args, "--json", "--json")
            self.reject(*args, "--js")
            self.reject(*args, "--json=false")
        for flags in (("--coverage", "--coverage"), ("--cov",), ("--coverage=true",)):
            self.reject("probe", OLD, SEEDS, *flags)

    def test_end_of_options_allows_option_like_paths(self):
        # argparse must still consume these as the three file names.
        with tempfile.TemporaryDirectory() as directory:
            names = ("--gate=strict", "--gate=observed", "--json")
            for name, source in zip(names, (OLD, NEW, SEEDS)):
                (Path(directory) / name).write_bytes((ROOT / source).read_bytes())
            p = subprocess.run([sys.executable, "-Bm", "tool_contract_lab", "diff", "--", *names],
                               cwd=directory, env=dict(os.environ, PYTHONPATH=str(ROOT)),
                               capture_output=True, text=True, timeout=10)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertTrue(p.stdout.startswith("diff | FAIL | gate=strict"))


class SourceTests(unittest.TestCase):
    def test_version_matches_package_and_docs(self):
        cfg = configparser.ConfigParser()
        cfg.read(ROOT / "setup.cfg")
        version = cfg.get("metadata", "version")
        self.assertEqual(cli("--version").stdout.strip(), "tool-contract-lab " + version)
        for file in ("README.md", "README.zh-CN.md"):
            self.assertIn("tool_contract_lab-" + version + "-py3-none-any.whl",
                          (ROOT / file).read_text(encoding="utf8"))

    def test_source_manifest_has_quickstart_files(self):
        paths = set()
        for line in (ROOT / "MANIFEST.in").read_text(encoding="utf8").splitlines():
            if line.startswith("include "):
                paths.update(line.split()[1:])
        for name in ("LICENSE", "README.md", "README.zh-CN.md", "pyproject.toml",
                     "setup.cfg", "MANIFEST.in", "tests/test_release.py"):
            self.assertIn(name, paths)
        examples = {name for name in paths if name.startswith("examples/")}
        self.assertEqual(len(examples), 14)
        for path in paths:
            self.assertTrue((ROOT / path).is_file(), path)
        for readme in ("README.md", "README.zh-CN.md"):
            for line in (ROOT / readme).read_text(encoding="utf8").splitlines():
                for token in line.split():
                    if token.startswith("examples/") and token.endswith(".json"):
                        self.assertIn(token, examples)
