import json
import unittest
from decimal import Decimal
from itertools import product
from unittest.mock import patch

from tool_contract_lab.compare import narrowing, risks
from tool_contract_lab.data import Budget, Problem, decode, fingerprint, load
from tool_contract_lab.probe import generate
from tool_contract_lab.report import analyze
from tool_contract_lab.schema import cases, contract
from tool_contract_lab.validate import evaluate, issues


def parsed(value):
    return decode(json.dumps(value).encode("ascii"))


def version(schema, output=None, name="x"):
    return contract(parsed({
        "format": "tool-contract/v1",
        "tools": {name: {"input": schema, "output": output if output is not None else schema}},
    }))


def sample(value, **extra):
    return parsed(dict(id="a", tool="x", side="input", value=value, **extra))


class TestData(unittest.TestCase):
    def test_invalid_json(self):
        for raw, code in [
            (b'{"a":{"b":1,"\\u0062":2}}', "duplicate_key"),
            (b'{"v":-Infinity}', "nonfinite"), (b'NaN', "nonfinite"),
            (b'"\xff"', "encoding"), (b'"\\ud800"', "unicode"),
            (b'{"\\udc00":2}', "unicode"), (b"[] []", "json"),
            (b"1" * 97, "number_limit"), (b"2e-1000", "number_limit"),
            (b"3e" + b"9" * 90, "number_limit"),
            (b"[" * 49 + b"]" * 49, "depth_limit"),
            (b'["' + b"a" * 8193 + b'"]', "string_limit"),
            (b'{"' + b"a" * 129 + b'":0}', "string_limit"),
            (b"[" + b"1," * 19999 + b"0]", "node_limit"),
            (b'"' + b" " * 524287 + b'"', "size_limit"),
        ]:
            with self.subTest(code=code), self.assertRaises(Problem) as error:
                decode(raw)
            self.assertEqual(error.exception.detail["code"], code)

    def test_escaped_structural_characters(self):
        text = '"]' + "\\[" * 200 + "🌱"
        self.assertEqual(parsed(text), text)

    def test_regular_only(self):
        with self.assertRaises(Problem) as error:
            load(".")
        self.assertEqual(error.exception.detail["code"], "file_type")

    def test_fingerprints(self):
        a = decode(b'{"a":100, "b":[0,-0.0,1.0]}')
        b = decode(b'{"b":[0.0,0,1e0],"a":1e2}')
        self.assertEqual(fingerprint(a), fingerprint(b))
        self.assertNotEqual(fingerprint(parsed(True)), fingerprint(parsed(1)))
        self.assertNotEqual(fingerprint(parsed([1, 2])), fingerprint(parsed([2, 1])))
        self.assertNotEqual(fingerprint(decode(b"1.00000000000000000000000000001")),
                            fingerprint(decode(b"1")))

    def test_decimal_ordering(self):
        value = decode(b"9007199254740993")
        self.assertEqual(value, Decimal("9007199254740993"))
        schema = decode(b'{"type":"number","maximum":9007199254740992}')
        self.assertEqual(next(issues(schema, value, Budget()))["code"], "maximum")


class TestDialect(unittest.TestCase):
    def test_malformed_schema(self):
        for schema in [
            None, [], {"type": "any"}, {"type": "integer", "minimum": True},
            {"type": "boolean", "enum": [1]}, {"type": "null", "enum": []},
            {"type": "number", "enum": [1, 1.0]},
            {"type": "number", "minimum": 2, "maximum": 1},
            {"type": "object", "required": ["x"]},
            {"type": "object", "properties": []},
            {"type": "object", "additionalProperties": "yes"},
            {"type": "string", "minLength": -1},
            {"type": "string", "maxLength": 1.1},
        ]:
            with self.subTest(schema=schema), self.assertRaises(Problem):
                version(schema)

    def test_unknown(self):
        for schema in [
            True, {"$ref": "file:///ignored"}, {"type": ["null", "integer"]},
            {"type": "array"}, {"type": "array", "items": []},
            {"type": "object", "additionalProperties": {}},
            {"type": "string", "pattern": "^a"}, {"type": "object", "enum": [{}]},
            {"type": "string", "minimum": 1},
        ]:
            with self.subTest(schema=schema):
                v = version(schema, {"type": "string"})
                self.assertEqual(v.opaque, {("x", "input")})
                self.assertEqual(evaluate(v, sample(1), Budget())["status"], "unknown")
                output = dict(sample("ok"), side="output")
                self.assertEqual(evaluate(v, output, Budget())["status"], "valid")

    def test_schema_depth(self):
        nested = {"type": "null"}
        for _ in range(16):
            nested = {"type": "array", "items": nested}
        with self.assertRaises(Problem) as error:
            version(nested)
        self.assertEqual(error.exception.detail["code"], "schema_depth")

    def test_case_envelope(self):
        row = sample(0)
        for bad in [[], [row] * 257, [row, row], [dict(row, id="")],
                    [dict(row, side="args")], [dict(row, tool="typo")],
                    [dict(row, expect=False)], [dict(row, command="ignored")]]:
            with self.subTest(count=len(bad)), self.assertRaises(Problem):
                cases(bad, version({"type": "number"}))

    def test_type_boundaries(self):
        for schema, good, bad in [
            ({"type": "integer", "minimum": -1, "maximum": 1}, [-1, 1.0], [1.1, True, 2]),
            ({"type": "number", "enum": [1, 0.5]}, [1.0, 0.5], [True, 0, "1"]),
            ({"type": "boolean"}, [True, False], [1, 0, "false"]),
            ({"type": "null"}, [None], ["null", False]),
            ({"type": "string", "minLength": 1, "maxLength": 1}, ["🌱", "水"], ["", "é"]),
            ({"type": "object"}, [{"extra": 42}], [[], None]),
            ({"type": "array", "items": {"type": "null"}, "minItems": 1,
              "maxItems": 1}, [[None]], [[], [None, None], [0]]),
        ]:
            v = version(schema)
            for values, status in [(good, "valid"), (bad, "invalid")]:
                for value in values:
                    with self.subTest(schema=schema, value=value):
                        self.assertEqual(evaluate(v, sample(value), Budget())["status"], status)

    def test_pointer_and_limit(self):
        v = version({"type": "object", "properties": {"a~/": {"type": "null"}},
                     "required": ["a~/"], "additionalProperties": False})
        verdict = evaluate(v, sample({str(i): None for i in range(7)}), Budget())
        self.assertEqual(verdict["issues"][0]["path"], "/a~0~1")
        self.assertEqual(len(verdict["issues"]), 6)
        self.assertTrue(verdict["more"])

    def test_budget(self):
        s = {"type": "array", "items": {"type": "integer", "enum": list(range(64))}}
        with self.assertRaises(Problem) as error:
            evaluate(version(s), sample([0] * 4000), Budget())
        self.assertEqual(error.exception.detail["code"], "work_limit")


class TestDiff(unittest.TestCase):
    def test_directions(self):
        left = version({"type": "integer"})
        right = version({"type": "number"})
        self.assertEqual([(r["side"], r["direction"]) for r in risks(left, right)],
                         [("output", "new_to_old")])

    def test_object_evolution(self):
        start = {"type": "object", "properties": {"old": {"type": "null"}}}
        end = {"type": "object", "properties": {"new": {"type": "integer"}},
               "required": ["new"], "additionalProperties": False}
        self.assertEqual({r[0] for r in narrowing(start, end)},
                         {"now_required", "closed", "field_removed", "field_restricted"})

    def test_removed_tool(self):
        old = version({"type": "null"})
        new = version({"type": "null"}, name="renamed")
        report = analyze({}, old, new, [sample(None)], "observed")
        self.assertEqual(report["summary"]["broken"], 1)
        self.assertEqual(report["potential"][0]["code"], "removed")
        self.assertEqual(report["exit"], 1)

    def test_static_risk_for_every_witness_in_small_domain(self):
        schemas = [{"type": t} for t in ("string", "number", "integer", "null", "boolean")]
        schemas += [{"type": "number", "minimum": 0}, {"type": "integer", "enum": [0]},
                    {"type": "string", "maxLength": 0}]
        scalars = [None, True, "", "a", 0, -1, 0.5]
        values = scalars + [[], {}, {"z": 0}] + [[x] for x in scalars]
        values += [{"x": x} for x in scalars]
        for s in schemas.copy():
            schemas.append({"type": "array", "items": s})
            for required, extra in product([[], ["x"]], [True, False]):
                schemas.append({"type": "object", "properties": {"x": s},
                                "required": required, "additionalProperties": extra})
        schemas = parsed(schemas)
        accepted = [set(i for i, v in enumerate(parsed(values))
                        if not list(issues(s, v, Budget()))) for s in schemas]
        for i, j in product(range(len(schemas)), repeat=2):
            if accepted[i] - accepted[j]:
                self.assertTrue(list(narrowing(schemas[i], schemas[j])),
                                (schemas[i], schemas[j]))

    def test_static_cap(self):
        props = {str(i): {"type": "integer"} for i in range(64)}
        old = version({"type": "object", "properties": props})
        new = version({"type": "object", "properties": {
            k: {"type": "string"} for k in props}, "required": list(props)})
        report = analyze({}, old, new, [], "strict")
        self.assertEqual(len(report["potential"]), 128)
        self.assertTrue(report["more_potential"])
        self.assertGreater(report["summary"]["potential"], 128)

    def test_report_limit(self):
        old = version({"type": "null"})
        with patch("tool_contract_lab.report.MAX_REPORT", 1), self.assertRaises(Problem):
            analyze({}, old, old, [], "strict")


class TestProbes(unittest.TestCase):
    def test_no_circular_labels(self):
        v = version({"type": "number", "minimum": 0, "maximum": 1})
        with patch("tool_contract_lab.probe.evaluate", return_value={"status": "valid"}) as f:
            generated = decode(generate(v, [sample(0.5)]).encode())
        self.assertEqual(f.call_count, 1)
        self.assertEqual({r["expect"] for r in generated}, {"valid", "invalid"})
        self.assertEqual(analyze({}, v, None, generated, "strict")["exit"], 0)

    def test_large_bounds_do_not_allocate(self):
        v = version({"type": "string", "maxLength": 10**80})
        self.assertLess(len(generate(v, [sample("x")])), 512)

    def test_nonpositive_seeds(self):
        v = version({"type": "null"})
        for row in [sample(1), sample(None, expect="valid")]:
            with self.assertRaises(Problem):
                generate(v, [row])

    def test_probe_count(self):
        with self.assertRaises(Problem) as error:
            generate(version({"type": "null"}), [sample(None)] * 129)
        self.assertEqual(error.exception.detail["code"], "case_count")
