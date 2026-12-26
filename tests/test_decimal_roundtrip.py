"""Decimal serialization must respect the same limits as JSON ingestion."""

import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal, localcontext
from pathlib import Path

from tool_contract_lab.data import canonical, decode, fingerprint

ROOT = Path(__file__).resolve().parents[1]


def cli(*args, code=0):
    result = subprocess.run([sys.executable, "-B", "-m", "tool_contract_lab", *args],
                            cwd=ROOT, capture_output=True, timeout=10, encoding="utf-8")
    if result.returncode != code:
        raise AssertionError((args, result.returncode, result.stderr[:400], result.stdout[:250]))
    return result


def token(length, negative=False):
    sign = "-" if negative else ""
    return sign + "1" * (length - len(sign) - 5) + "0e999"


class TestDecimalRoundTrip(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.schema = root / "schema.json"
        self.outputs = root / "outputs.json"
        self.outputs.write_text('{"t":{"type":"null"}}')
        self.contract = root / "contract.json"
        self.cases = root / "cases.json"

    def convert(self, text, code=0):
        self.schema.write_text(text)
        return cli("import", "schema", self.schema, "--name", "t",
                   "--outputs", self.outputs, code=code)

    def test_real_cli_limits_and_adjacent_values(self):
        for length in (93, 94, 95, 96):
            for negative in (False, True):
                with self.subTest(length=length, negative=negative):
                    literal = token(length, negative)
                    self.assertEqual(len(literal), length)
                    schema = '{"type":"number","maximum":' + literal + '}'
                    native = ('{"format":"tool-contract/v1","tools":{"t":{"input":' +
                              schema + ',"output":{"type":"null"}}}}')
                    self.contract.write_text(native)
                    # Neighbor the bound by one unit in the original coefficient.
                    larger = str(int(literal.split("e")[0]) + 1) + "e999"
                    self.cases.write_text(
                        '[{"tool":"t","id":"edge","side":"input","value":' + literal +
                        '},{"tool":"t","id":"above","side":"input","expect":"invalid",'
                        '"value":' + larger + '}]')
                    before = cli("check", self.contract, self.cases, "--json")
                    result = self.convert(schema)
                    self.assertEqual(json.loads(result.stderr)["fingerprint"],
                                     json.loads(before.stdout)["inputs"]["baseline"])
                    parsed = decode(result.stdout.encode())
                    maximum = parsed["tools"]["t"]["input"]["maximum"]
                    self.assertEqual(maximum, Decimal(literal))
                    self.contract.write_text(result.stdout)
                    after = cli("check", self.contract, self.cases, "--json")
                    self.assertEqual(after.stdout, before.stdout)
                    self.assertEqual(json.loads(after.stdout)["cases"][1]["baseline"]
                                     ["issues"][0]["code"], "maximum")

    def test_reject_oversize_before_conversion(self):
        for literal in (token(97), token(97, True), "1e1000", "-1e-1000", "0e1000",
                        "0" + "." + "0" * 95):
            with self.subTest(literal=literal):
                result = self.convert('{"type":"number","maximum":' + literal + '}', code=2)
                self.assertEqual(result.stdout, "")
                error = json.loads(result.stderr)["error"]
                self.assertEqual((error["code"], error["source"]),
                                 ("number_limit", "declarations"))

    def test_exact_fallback_and_fingerprints(self):
        values = ["0", "-0", "-0.000", "0e999", "1.2300", "-100.00", "1e-999",
                  "1" * 96, "0." + "1" * 94, "-" + "1" * 90 + "e-999",
                  "9" * 85 + "0" * 7 + "e999", token(96), token(96, True)]
        with localcontext() as ctx:
            ctx.prec = 3
            for text in values:
                with self.subTest(text=text):
                    value = decode(text.encode())
                    rendered = canonical(value, normalize=False)
                    self.assertLessEqual(len(rendered), 96)
                    again = decode(rendered.encode())
                    self.assertEqual(again.as_tuple(), value.as_tuple())
                    self.assertEqual(fingerprint(again), fingerprint(value))
                    self.assertEqual(canonical(again, normalize=False), rendered)
        for a, b in [("-0.000", "0"), ("-120.00", "-12e1"), ("10e999", "100e998")]:
            self.assertEqual(fingerprint(Decimal(a)), fingerprint(Decimal(b)))

    def test_output_side_and_mixed_decimals(self):
        literal = token(96, True)
        output = '{"type":"number","minimum":' + literal + '}'
        self.outputs.write_text('{"t":' + output + '}')
        data = '{"type":"number","enum":[-0.00,1.2300,' + token(96) + ']}'
        first = self.convert(data)
        second = self.convert(data)
        self.assertEqual((first.stdout, first.stderr), (second.stdout, second.stderr))
        parsed = decode(first.stdout.encode())
        self.assertEqual(parsed["tools"]["t"]["output"], decode(output.encode()))
        self.assertEqual(parsed["tools"]["t"]["input"], decode(data.encode()))
        self.assertEqual(fingerprint(parsed), json.loads(first.stderr)["fingerprint"])
        self.outputs.write_text('{"t":{"type":"number","maximum":' + token(97) + '}}')
        result = self.convert(data, code=2)
        self.assertFalse(result.stdout)
        self.assertEqual(json.loads(result.stderr)["error"]["source"], "outputs")

    def test_probe_seed_and_recheck(self):
        self.contract.write_text('{"format":"tool-contract/v1","tools":{"t":'
                                 '{"input":{"type":"number"},"output":{"type":"null"}}}}')
        self.cases.write_text('[{"id":"seed","tool":"t","side":"input","value":' +
                              token(96) + '}]')
        probes = cli("probe", self.contract, self.cases)
        self.assertEqual(decode(probes.stdout.encode())[0]["value"], Decimal(token(96)))
        self.cases.write_text(probes.stdout)
        cli("check", self.contract, self.cases)
