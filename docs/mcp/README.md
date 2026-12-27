# Compare two offline MCP tool lists

[中文](README.zh-CN.md)

Use a checkout or source distribution containing this directory. Run the commands from its root with Python 3.9+. With that build installed, substitute `tool-contract-lab` for `python3 -m tool_contract_lab`. No server, model or network is involved. These synthetic lists describe a loom planner.

```sh
set -eu
d=docs/mcp
work=$(mktemp -d)
python3 -m tool_contract_lab import mcp "$d/before.json" --outputs "$d/outputs.json" > "$work/old.json"
python3 -m tool_contract_lab import mcp "$d/after.json" --outputs "$d/outputs.json" > "$work/new.json"
python3 -m tool_contract_lab diff "$work/old.json" "$work/new.json" "$d/seeds.json" --gate observed
python3 -m tool_contract_lab probe "$work/old.json" "$d/seeds.json" --coverage > "$work/probes.json"
python3 -m tool_contract_lab check "$work/old.json" "$work/probes.json"
# Expect exit 1 from the observed gate. An import or usage error would be 2.
status=0
python3 -m tool_contract_lab diff "$work/old.json" "$work/new.json" "$work/probes.json" --gate observed --json || status=$?
test "$status" = 1
```

All four seeds still pass. The default strict gate already flags two static risks. The old contract generates 23 labeled examples here, including two witnesses the seeds miss.

| Value for `loom.palette` | Change | Verdict |
| --- | --- | --- |
| Input `{"spools":8}` | Maximum decreases from 8 to 6 | `broken` |
| Output `["rust","mint","rust"]` | Maximum length increases from 2 to 3 | `newly_accepted` |

A wider output may break an older consumer. These are schema judgments on supplied or generated values. Probes cannot establish full coverage or predict actual server responses.

## What to supply

- Save one complete `tools/list` result (like [after.json](after.json)) or one JSON-RPC 2.0 success containing it (like [before.json](before.json)). The ID must be a string or integer. A response has no method field. You must establish its provenance. Requests, errors, batches, bare tool arrays, extra envelope fields and **any** `nextCursor` fail. Collect and verify all pages yourself before providing one complete snapshot. A final page alone may omit prior tools.
- The [2026-07-28 tools specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools), [base protocol](https://modelcontextprotocol.io/specification/2026-07-28/basic) and [types](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/schema/2026-07-28/schema.ts) define the current shape. Supply `resultType: "complete"`, nonnegative numeric `ttlMs` and `cacheScope` of `public` or `private` together. Any supported single output type, including array or scalar, is allowed. With all three absent the importer applies the [2025-11-25 shape](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/schema/2025-11-25/schema.ts) and requires object outputs. The shape is a local parsing rule. No protocol version is negotiated.
- Each tool needs a unique case-sensitive local name matching `[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}` and an explicit object `inputSchema`. Use an object with `additionalProperties: false` and no properties to allow only empty arguments. Open objects remain open.
- Each output validates the **value of `structuredContent`**. Exclude the call envelope, text blocks and error results. Supply `outputSchema` directly or fill only missing names via [outputs.json](outputs.json). Omit `--outputs` when all outputs are inline. A local map asserts an expectation the server has not declared. Missing, duplicate, conflicting (even identical), null and extra entries fail. A schema declaring `{"type":"null"}` is distinct from a missing schema and is supported for the current shape.
- Only the [local subset](../../README.md) applies. Absent `$schema` defaults to 2020-12. The only accepted explicit URI is `https://json-schema.org/draft/2020-12/schema` at a schema root. One explicit type per node, scalar enums, simple bounds, declared object fields and homogeneous arrays are supported. Other dialects, references, union types, composition, patterns, defaults, `x-mcp-header`, tool `execution` and unknown fields fail the entire import. Limits include 512 KiB per file, 1–64 tools and 16 schema levels.
- Text titles and descriptions are omitted. Tool annotation hints and icons receive shape checks only. Result and tool `_meta` must be objects and remain opaque. No URI is fetched, metadata interpreted or tool invoked. This importer cannot verify protocol compliance, service identity, authorization or behavior. Use synthetic files without secrets.

On success stdout contains one `tool-contract/v1` file. The `tool-import/v1` stderr audit records source fingerprints, each output source and pointer, omitted annotation and metadata paths, shape and explicit dialect paths. The map digest is absent if no map was supplied. A change confined to metadata can change the source digest while preserving the contract fingerprint. Exit 2 leaves stdout empty and reports an error on stderr. Redirect only to fresh files because the shell opens destinations before validation.
