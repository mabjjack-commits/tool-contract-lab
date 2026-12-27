"""Offline MCP snapshot tests through the public CLI."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "docs" / "mcp"
OBJECT = {"type": "object"}
DIALECT = "https://json-schema.org/draft/2020-12/schema"


def tool(name="lab.test", **changes):
    return {"name": name, "inputSchema": OBJECT, "outputSchema": OBJECT, **changes}


def current(*tools, **changes):
    return {"tools": list(tools), "resultType": "complete", "cacheScope": "private",
            "ttlMs": 0, **changes}


def rpc(result, **changes):
    return {"jsonrpc": "2.0", "id": "synthetic", "result": result, **changes}


class MCPTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def cli(self, *cmd, code=0):
        p = subprocess.run([sys.executable, "-B", "-m", "tool_contract_lab", *cmd],
                           cwd=ROOT, capture_output=True, timeout=12, encoding="utf8")
        self.assertEqual(p.returncode, code, p.stderr[:500])
        if code == 2:
            self.assertEqual(p.stdout, "")
        return p

    def convert(self, data, outputs=None, error=None, *options):
        def save(name, value):
            path = self.tmp / name
            path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())
            return path

        args = ["import", "mcp", save("input.json", data)]
        if outputs is not None:
            args += ["--outputs", save("outputs.json", outputs)]
        p = self.cli(*args, *options, code=2 if error else 0)
        audit = json.loads(p.stderr)
        self.assertEqual(audit["format"], "tool-import/v1")
        if error:
            self.assertEqual(audit["error"]["code"], error, audit)
            return audit["error"]
        self.assertEqual(audit["provider"], "mcp")
        return json.loads(p.stdout)["tools"], audit

    def test_rpc_result_order_and_opaque_metadata(self):
        params = {"$schema": DIALECT, "type": "object", "properties": {
            "$schema": {"type": "integer"}, "title": {"type": "boolean"}}}
        item = tool(inputSchema=params, title="private-text", description="private-text",
                    annotations={"readOnlyHint": True}, _meta={"label": "private-text"},
                    icons=[{"src": "https://example.invalid/private-text", "theme": "dark",
                            "sizes": ["any"], "mimeType": "image/png"}])
        data = current(item, tool("LAB.test"), _meta={"synthetic": "private-text"})
        tools, audit = self.convert(rpc(data))
        self.assertNotIn("private-text", json.dumps([tools, audit]))
        self.assertEqual(tools["lab.test"]["input"]["properties"], params["properties"])
        self.assertNotIn("$schema", tools["lab.test"]["input"])
        self.assertNotIn("outputs", audit["inputs"])
        self.assertIn("/result/tools/0/icons", audit["mcp"]["omitted_metadata"])
        self.assertEqual(audit["mcp"]["explicit_2020_12"]["declarations"],
                         ["/result/tools/0/inputSchema/$schema"])
        direct, other = self.convert(current(tool("LAB.test"), item))
        self.assertEqual(tools, direct)
        self.assertEqual(audit["fingerprint"], other["fingerprint"])
        self.assertNotEqual(audit["inputs"], other["inputs"])

    def test_object_only_legacy_profile_and_current_scalars(self):
        for data in ({"tools": [tool()]}, rpc({"tools": [tool()]}, id=0)):
            _, audit = self.convert(data)
            self.assertEqual(audit["mcp"]["shape"], "2025-11-25")
        for shape in ({"type": "null"}, {"type": "array", "items": {"type": "number"}}):
            item = tool(outputSchema=shape)
            tools, _ = self.convert(current(item))
            self.assertEqual(tools["lab.test"]["output"], shape)
            self.convert({"tools": [item]}, error="output_root")
            del item["outputSchema"]
            self.convert({"tools": [item]}, {"lab.test": shape}, "output_root")

    def test_rpc_errors_pages_and_incomplete_results(self):
        data = current(tool())
        for bad, code in [
            (rpc(data, error={}), "unsupported_field"), (rpc(data, id=True), "rpc_id"),
            (rpc(data, id=None), "rpc_id"), (rpc(data, id=1.5), "rpc_id"),
            (rpc(data, jsonrpc="1.0"), "rpc_version"), (rpc(None), "declaration"),
            ({"jsonrpc": "2.0", "method": "tools/list", "id": 2}, "missing_field"),
            (rpc(current(tool(), nextCursor="")), "incomplete_list"),
            ({"tools": [tool()], "nextCursor": None}, "incomplete_list"),
            (current(tool(), resultType="input_required"), "result_type"),
            (current(tool(), ttlMs=-1), "cache_hint"), (current(tool(), ttlMs=True), "cache_hint"),
            (current(tool(), cacheScope="shared"), "cache_hint"),
            ({"tools": [tool()], "resultType": "complete"}, "cache_hint"),
            ({"tools": [tool()], "ttlMs": 1}, "result_type"),
            (current(), "tool_count"), ([tool()], "declaration"),
        ]:
            with self.subTest(bad=bad):
                self.convert(bad, error=code)

    def test_explicit_output_map_only_for_gaps(self):
        plain = {"name": "a", "inputSchema": OBJECT}
        data = current(plain, tool("b"))
        output = {"$schema": DIALECT, "type": "boolean"}
        tools, audit = self.convert(data, {"a": output})
        self.assertEqual(tools["a"]["output"], {"type": "boolean"})
        self.assertEqual(audit["tools"]["a"]["output_source"], "outputs")
        self.assertEqual(audit["tools"]["b"]["output_source"], "declarations")
        self.assertEqual(audit["tools"]["b"]["output_path"], "/tools/1/outputSchema")
        self.assertEqual(audit["mcp"]["explicit_2020_12"]["outputs"], ["/a/$schema"])
        for outputs, code in [(None, "missing_output"), ({}, "missing_output"),
                              ({"a": output, "b": OBJECT}, "output_conflict"),
                              ({"a": output, "c": output}, "extra_output"),
                              ({"a": {"type": "string", "pattern": "."}}, "unsupported_schema"),
                              ({"a": {"$schema": "urn:other"}}, "schema_dialect"),
                              ({"a": None}, "schema"), ([], "output_map")]:
            self.assertEqual(self.convert(data, outputs, code)["source"], "outputs")
        self.convert(current(tool(outputSchema=None)), {"lab.test": OBJECT}, "schema")
        self.convert(data, {"a": output}, "usage", "--name", "override")

    def test_unknown_semantics_preserve_source_pointers(self):
        for bad, code, suffix in [
            (tool(inputSchema={"type": "string"}), "input_root", "inputSchema/type"),
            (tool(inputSchema={"type": "object", "$schema": "urn:other"}),
             "schema_dialect", "inputSchema/$schema"),
            (tool(outputSchema={"type": "object", "allOf": []}),
             "unsupported_schema", "outputSchema/allOf"),
            (tool(outputSchema=True), "unsupported_schema", "outputSchema"),
            (tool(execution={"taskSupport": "required"}), "unsupported_field", "execution"),
            (tool(annotations={"openWorldHint": 1}), "metadata", "annotations/openWorldHint"),
            (tool(icons=[{"src": False}]), "metadata", "icons/0"),
            (tool(_meta=[]), "metadata", "_meta"),
        ]:
            error = self.convert(rpc(current(tool("other"), bad)), error=code)
            self.assertEqual(error["path"], "/result/tools/1/" + suffix)
            self.assertEqual(error["source"], "declarations")
        for key, value in [("$ref", "file:///never"), ("oneOf", [OBJECT]), ("$schema", DIALECT),
                           ("x-mcp-header", "hidden"), ("pattern", ".")]:
            node = {"type": "string", key: value}
            bad = tool(inputSchema={"type": "object", "properties": {"a/b~": node}})
            error = self.convert(current(bad), error="unsupported_schema")
            self.assertEqual(error["path"], "/tools/0/inputSchema/properties/a~1b~0/" + key)

    def test_resource_bounds_duplicates_and_malformed_input(self):
        batch = [tool(str(i)) for i in range(64)]
        self.assertEqual(len(self.convert(current(*batch))[0]), 64)
        self.convert(current(*batch, tool("64")), error="tool_count")
        self.convert(current(tool(), tool()), error="duplicate_tool")
        self.convert(current(tool("a" * 97)), error="identifier")
        self.convert(current(tool("a/b")), error="identifier")
        self.convert(b'{"tools":[{"inputSchema":{},"inputSchema":{}}]}', error="duplicate_key")
        self.convert(b'{"tools":[NaN]}', error="nonfinite")
        self.convert(b" " * (512 * 1024 + 1), error="size_limit")
        self.convert(current(tool()), b'{"x":1,"x":2}', "duplicate_key")

    def test_instantiating_two_versions_and_probing(self):
        old, new, probes = [self.tmp / name for name in ("old", "new", "cases")]
        for path, source in [(old, "before.json"), (new, "after.json")]:
            p = self.cli("import", "mcp", DEMO / source, "--outputs", DEMO / "outputs.json")
            path.write_text(p.stdout, encoding="ascii")
        seeds = DEMO / "seeds.json"
        self.cli("diff", old, new, seeds, "--gate", "observed")
        self.cli("diff", old, new, seeds, code=1)
        generated = self.cli("probe", old, seeds, "--coverage")
        self.assertFalse(json.loads(generated.stderr)["exhaustive"])
        probes.write_text(generated.stdout, encoding="ascii")
        self.cli("check", old, probes)
        p = self.cli("diff", old, new, probes, "--gate", "observed", "--json", code=1)
        summary = json.loads(p.stdout)["summary"]
        self.assertEqual((summary["broken"], summary["newly_accepted"], summary["potential"]),
                         (1, 1, 2))
        self.assertEqual(summary["baseline_mismatches"], 0)
