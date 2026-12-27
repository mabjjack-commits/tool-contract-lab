# Tool Contract Lab

[简体中文](README.zh-CN.md) · Python 3.9+ · [MIT](LICENSE) · zero runtime dependencies

Catch a renamed argument, a missing result field or a newly accepted negative example before wiring a tool into an agent. **Tool Contract Lab** compares local JSON contracts with synthetic input and output snapshots. It never runs tools, resolves references, executes configuration, contacts a model or opens a network connection.

## Quick start

Fetch the repository once with Git, then run offline from its root. No account or installation required. If you have an unpacked source distribution, start there instead. Examples use a macOS or Linux shell. For single-line Python commands on Windows, replace `python3` with `py -3`.

```sh
git clone https://github.com/mabjjack-commits/tool-contract-lab.git
cd tool-contract-lab
```

**Find the regression.** Run this separately in an interactive shell. Expect exit **1**.

```sh
python3 -m tool_contract_lab diff examples/v1.json examples/v2.json examples/cases.json
```

```text
diff | FAIL | gate=strict
cases=8  baseline_mismatches=0  broken=3  newly_accepted=1  unknown_cases=0  potential=4  unsupported=0
```

The tray planner now rejects sage (`sage`), 24 cells (`full`) and four output rows (`held`), yet accepts zero cells (`empty`). Static analysis also flags `pending` as a risk for older clients. The four static risks can overlap the observed changes.

**Check the fallback.** Keep v1 for now. Expect `check | PASS | gate=strict`, all eight expectations met and exit **0**. This checks the fallback only. To fix v2, [test a compatible revision](#test-a-compatible-revision) under the same strict gate.

```sh
python3 -m tool_contract_lab check examples/v1.json examples/cases.json
```

## Optional installation

The source distribution includes 14 files under `examples/`, four synthetic MCP fixtures under `docs/mcp/`, tests, both guides and the MIT license. Retain the copyright and permission notice when redistributing the code. Keep the source directory for the examples after installing the wheel.

For a console command, run these steps in a fresh checkout with `venv` and pip. This may download build dependencies. Expect `tool-contract-lab 0.3.0`.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/tool-contract-lab --version
```

For an offline build and install, use a separate activated environment with pip, setuptools 58+ and wheel already available.

```sh
python3 -m pip wheel --no-index --no-build-isolation --no-deps -w dist .
python3 -m pip install --no-index --no-deps dist/tool_contract_lab-0.3.0-py3-none-any.whl
tool-contract-lab --version
```

Runtime uses only the standard library. Contract and report formats remain at v1. Run `python3 -m unittest discover -s tests -v` for the test suite. In a full checkout, `python3 -I ci/smoke.py` on CPython 3.11–3.13 installs hash-locked build tools, builds the wheel from the sdist and checks it in an isolated environment.

## Test a compatible revision

Suppose the goal is to add dill while preserving the original constraints. Repair a temporary copy of v2, rerun the original cases under the same strict gate, then check dill separately.

```sh
work=$(mktemp -d) &&
python3 - "$work" <<'PY' &&
import json, sys
from pathlib import Path
doc = json.loads(Path("examples/v2.json").read_text(encoding="utf-8"))
tool = doc["tools"]["tray.plan"]
inputs, outputs = tool["input"]["properties"], tool["output"]["properties"]
inputs["crop"]["enum"].extend(["sage", "dill"])
inputs["cells"].update(minimum=1, maximum=24)
outputs["rows"]["maxItems"] = 4
outputs["state"]["enum"].remove("pending")
folder = Path(sys.argv[1])
(folder / "fixed.json").write_text(json.dumps(doc), encoding="utf-8")
new = {"id": "dill", "tool": "tray.plan", "side": "input", "value": {"crop": "dill", "cells": 1}}
(folder / "dill.json").write_text(json.dumps([new]), encoding="utf-8")
PY
python3 -m tool_contract_lab diff examples/v1.json "$work/fixed.json" examples/cases.json &&
python3 -m tool_contract_lab check "$work/fixed.json" "$work/dill.json"
```

Expect `diff | PASS | gate=strict`, zero `broken`, `newly_accepted` and `potential` findings, and exit **0**. The second check should show `dill tray.plan.input expect=valid valid [ok]`. A passing declaration still needs an implementation test. This edit uses only integers and strings for the changed fields. Avoid default float decoding for high-precision decimal bounds.

## Import an MCP tool list

Version 0.3.0 accepts a complete offline `tools/list` result or JSON-RPC success response. For each tool, provide an object `inputSchema` and either an inline `outputSchema` or a local mapping for the missing output. Output cases use the value of `structuredContent`. The importer rejects continuations, overlapping declarations and unsupported schema rules. It cannot detect missing earlier pages or verify server behavior.

```sh
python3 -m tool_contract_lab import mcp docs/mcp/before.json --outputs docs/mcp/outputs.json
```

The contract goes to stdout and the audit to stderr. [Compare two snapshots with diff and probe](docs/mcp/README.md) to see an input rejected and a previously invalid output accepted. The guide lists the supported MCP shapes and JSON Schema subset.

## Import OpenAI, Anthropic or standalone declarations

The offline `import` command reads a **developer-supplied tool declaration** and a separate JSON object mapping every tool name to its output schema. A declaration of arguments alone cannot tell us what the implementation returns. `--outputs` is a local convention. Keep both files free of real requests, prompts and secrets.

Try the fictional fabric cutter. Each command runs from the source directory, using a fresh temporary directory. The last command intentionally exits 1.

```sh
d=examples/import
work=$(mktemp -d)
python3 -m tool_contract_lab import openai-chat "$d/chat.json" --outputs "$d/outputs.json" > "$work/old.json"
python3 -m tool_contract_lab import anthropic "$d/revised.json" --outputs "$d/outputs.json" > "$work/new.json"
python3 -m tool_contract_lab check "$work/old.json" "$d/cases.json"
python3 -m tool_contract_lab probe "$work/old.json" "$d/seeds.json" > "$work/probes.json"
python3 -m tool_contract_lab check "$work/old.json" "$work/probes.json"
python3 -m tool_contract_lab diff "$work/old.json" "$work/new.json" "$d/cases.json"
```

The original contract passes four examples and 26 generated probes. The revised declaration rejects the previous maximum of 120.5 mm and admits zero. The unchanged [Anthropic example](examples/import/anthropic.json) and the two other formats below reproduce the original contract byte for byte.

| Explicit format | Accepted declaration | Official reference |
| --- | --- | --- |
| [`openai-chat`](examples/import/chat.json) | `type: "function"` with nested `function.name` and `function.parameters` | [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) |
| [`openai-responses`](examples/import/responses.json) | `type: "function"`, `name` and `parameters` on the same object | [Function calling](https://developers.openai.com/api/docs/guides/function-calling) |
| [`anthropic`](examples/import/anthropic.json) | `name` and `input_schema` for a client tool | [Claude tool definitions](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools) |
| [`schema`](examples/import/schema.json) | One standalone input schema of any supported root type. Supply `--name reel_cut` for this example. | [JSON Schema annotations](https://json-schema.org/understanding-json-schema/reference/annotations) |

Provider modes accept a single tool object, a list of 1–64 such objects, or a wrapper containing only a `tools` list. Supply the arguments schema explicitly with an object root. The input name must start with an ASCII letter, digit or underscore, followed by those characters or hyphens, up to 64 characters for OpenAI or 96 for Anthropic. The local subset can exclude provider-valid names or options. Standalone schemas use the ordinary local ID rules. Output types follow the same local subset, including scalar roots. See the [output schema map](examples/import/outputs.json).

Only optional string `description` and boolean `strict` are accepted alongside the listed provider fields, inside `function` for Chat Completions. Other envelope fields, built-in tools, omitted parameters, mixed formats and inline output extensions fail. Duplicate names, duplicate JSON keys, missing or extra output schemas and unrecognized constraints reject the entire batch. No reference, including a local `$ref`, is resolved. Even `$schema`, `oneOf`, `default`, `format`, `pattern` and nullable unions are unsupported. A string `title` or `description` at a schema node is recorded by pointer and removed as an annotation. Properties with those names remain intact.

**Scope.** Only the supplied validation rules are converted. No provider request, strict-mode emulation, SDK normalization or provider acceptance test occurs. For OpenAI `strict: true`, every input object must already disallow extra fields and require every property. This same conservative check applies when Responses omits `strict` because the API can normalize a schema. The importer never adds those constraints. The Anthropic strict flag is recorded only. A changed description or strict flag alone can change the audit without changing the converted contract.

**Streams and errors.** Exit 0 writes one complete `tool-contract/v1` JSON document to stdout and a `tool-import/v1` JSON audit to stderr. The audit identifies the source format, tool paths, strict flags, omitted annotations, source digests and converted contract fingerprint. Import failures exit 2, write no stdout and report the first detected error on stderr with a code, source and JSON Pointer. For example, omitting `--outputs` produces `missing_output`. [This reference example](examples/import/unsupported.json) produces `unsupported_schema` at `/input_schema/properties/thread/$ref`. Use a fresh path for redirection and check the exit code before replacing an existing contract. Shell redirection can truncate a destination even on failure.

The ordinary file and schema limits apply to both inputs and the serialized result. Import also allows at most 256 omitted annotations per file and a 1 MiB audit. A large combined document may exceed the output limit even if both files fit separately. No partial artifact is emitted.

## Describe one or more tools

Save this as `tools.json`. Both sides are required and can use any supported root type.

```json
{
  "format": "tool-contract/v1",
  "tools": {
    "tray.count": {
      "input": {
        "type": "object",
        "properties": {"cells": {"type": "integer", "minimum": 1}},
        "required": ["cells"],
        "additionalProperties": false
      },
      "output": {"type": "string", "enum": ["ready", "held"]}
    }
  }
}
```

Save independent snapshots in `cases.json`. Use `input` for decoded arguments and `output` for returned data. Omit `expect` to require a valid example. Negative examples must explicitly say `invalid`. A JSON string containing an object stays a string. IDs must be unique. Tool names and IDs match `[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}`. Extra envelope keys and references to undeclared baseline tools are errors.

```json
[
  {"id":"one","tool":"tray.count","side":"input","value":{"cells":1}},
  {"id":"bool","tool":"tray.count","side":"input","value":{"cells":true},"expect":"invalid"},
  {"id":"status","tool":"tray.count","side":"output","value":"ready"}
]
```

```sh
python3 -m tool_contract_lab check tools.json cases.json --json
```

### Supported dialect

`tool-contract/v1` is a small, explicit dialect inspired by JSON Schema. Every supported node has a single `type`. Validation is recursive and never coerces values.
In an [optional comparison](https://github.com/mabjjack-commits/tool-contract-lab/blob/c41a57f28a353f464b57b08c4808e8e00ea61b59/reference/README.md) on 78 synthetic inputs across 12 schemas, Tool Contract Lab 0.2.2 and `python-jsonschema` 4.26.0 agreed on all 78 with exact decimal decoding. Using Python’s default JSON decoder on the reference side changed 11 verdicts. This experiment covers only the shared subset.

| Type | Supported constraints |
| --- | --- |
| `object` | `properties` defaults to an empty map. `required` lists distinct declared names. `additionalProperties` is boolean and defaults to true. |
| `array` | One required `items` schema, optional `minItems` and `maxItems`. |
| `string` | `minLength` and `maxLength` count Unicode code points, without normalization. |
| `number`, `integer` | Inclusive `minimum` and `maximum`. Exact decimal comparison. Integral values such as 1.0 count as integers. |
| `boolean`, `null` | Strict JSON types. Booleans never count as numbers. |
| Any scalar | Optional `enum` of 1–64 distinct values of the declared type. Bounds also apply. |

Lengths and counts must be nonnegative integers. Inverted ranges, wrong keyword values and duplicate enum entries are errors. There is no satisfiability solver. A valid declaration can still accept no values.

A union or missing type, boolean schema, tuple or missing items, complex enum, schema-valued extra fields, or unrecognized keyword (including `pattern`, `description`, `$ref` and composition) makes the **whole affected side unknown**, even under an optional field. Other sides are still checked. Unsupported semantics anywhere block both gates, including on newly added tools. Unknown format versions are errors.

## Compare versions and set a CI gate

```sh
# Static only. With these versions the default gate exits 1.
python3 -m tool_contract_lab diff examples/v1.json examples/v2.json --json
# Both seeds still work. Static risks remain visible. Exit 0.
python3 -m tool_contract_lab diff examples/v1.json examples/v2.json examples/seeds.json --gate observed
# Unsupported pattern on the input side. Exit 2.
python3 -m tool_contract_lab diff examples/v1.json examples/unknown.json examples/cases.json
```

- **Observed** checks every snapshot against both versions. `broken` means valid became invalid or the tool disappeared. `newly_accepted` means invalid became valid. `baseline_mismatches` compares the original verdict with the label independently. A candidate admitting an old negative example can signal weakened validation.
- **Static** checks for removed tools and possible narrowing of input or output from old to new. For outputs only, it also checks new to old, since old consumers may reject new output shapes. Read a risk as “the target of this arrow may reject a value allowed by the source.” This includes changes to types, bounds, enums, required fields, extra fields and nested items. New tools alone introduce no static risk.
- **Uncertainty** is explicit. Static checks can overreport, for example when an enum already rules out a changed bound. An absent finding cannot prove compatibility. `without_positive` lists baseline sides without a passing positive example. The CLI cannot check a live implementation, input/output correlations, side effects or business logic.

| Exit | Meaning |
| --- | --- |
| 0 | Selected gate passed. |
| 1 | Baseline expectation mismatch, observed break or newly accepted example. Default `strict` also fails on potential risks. `--gate observed` requires examples and allows static findings. |
| 2 | Unknown semantics, malformed data, exceeded limit, I/O or usage error. Takes precedence over 1. |

Supply each option at most once. Both `--gate observed` and `--gate=observed` work. Omitting the gate selects `strict`. Repeated options (even with the same value), conflicting gates and abbreviations such as `--ga` exit 2 with a diagnostic on stderr and empty stdout. With `--json`, gate option errors use JSON on stderr. For missing positional arguments with no options except an optional single `--json`, `check` and `diff` retain the error report on stdout.

`check` and `diff` print a human report by default. Append `--json` for one `tool-report/v1` object on stdout, including gate failures, unknown semantics and data errors. The `result` is `pass`, `fail`, `unknown` or `error`. Errors have an `error` object with a code, path, message and source when known. Other reports include counts, per-example verdicts, static findings, unsupported paths and SHA-256 fingerprints. Example issue paths are JSON Pointers relative to the value, static paths relative to the side schema, unsupported paths relative to the contract. The empty pointer is the root.

Fingerprints use ASCII-escaped compact JSON, sorted object keys, normalized decimal numbers and preserved array order. They ignore file paths and whitespace. The report digest excludes itself and includes the selected gate and input digests. Changing an array's order, even an enum, can change a digest. Reports omit raw snapshot values but can reveal field names, IDs and limits. Use synthetic data only.

## Generate boundary probes

```sh
python3 -m tool_contract_lab probe examples/v1.json examples/seeds.json > probes.json
python3 -m tool_contract_lab check examples/v1.json probes.json
python3 -m tool_contract_lab diff examples/v1.json examples/v2.json probes.json --json
```

Start with valid examples **without** an `expect` key. The generator validates seeds once, then assigns expectations by construction without consulting verdicts on generated examples. It keeps each seed and tries wrong types, missing fields, forbidden extras, selected array lengths, the first array item, and bounds inside present properties. Numeric probes use a unit step for bounds of magnitude at most 10¹² with decimal exponent at least −12, skipping fractional integer bounds. String probes use bounds up to 512. For an enum, a negative membership probe must have the correct type and satisfy the bounds. To cross a bound in isolation, the generator uses an enum member beyond it if one exists. It skips positive enum edges and wrong-type mutations that would also fail the enum.

When a nonempty seed array is already at `maxItems`, its first valid element is repeated. For example, a limit of 1 on integers yields `[7,7]` from `[7]`. Raising the limit to 2 now exposes a newly accepted case. An empty array at a zero limit has no element to copy, so the generator skips this probe unless the item type is `null`. It never pads a short array to reach its limit.

Use `probe ... --coverage > probes.json 2> coverage.json` to get a separate `tool-probe/v1` summary on success. It counts skipped targets and shows up to 32 reasons with seed IDs and schema pointers. A count of zero cannot establish complete coverage. Without the flag, success leaves stderr empty. Usage and generation errors exit 2 with a diagnostic on stderr and empty stdout. Always check the exit status before reading either file.

If upgrading from 0.1, regenerate affected probes from the **old** contract. For example, an existing `[7,null]` remains invalid for integer items even after the length limit is raised. Keep the same regenerated file for both versions. IDs and counts can change between generator releases.

## Resource limits and provenance

Each UTF-8 regular file is limited to 512 KiB, 48 nested containers, 20,000 JSON values, 8,192 code points per string and 128 per key. Number tokens are limited to 96 characters and absolute decimal tuple exponent 999. Duplicate keys (including escaped equivalents), nonfinite numbers and unpaired surrogates reject the file.

Each contract supports up to 64 tools, 16 schema levels, 64 properties per object and 128 unsupported findings. A suite contains 1–256 examples. A run has 200,000 validation steps, counting visited schemas, enumerations and object fields. Reports reserve 1 MiB, showing six issues per verdict and 128 static findings with explicit overflow flags and full static counts. Generation respects the same file and case limits.

All fixtures were written for this project. No model outputs, production logs, account data or external datasets are needed. [CI](https://github.com/mabjjack-commits/tool-contract-lab/actions/workflows/test.yml) runs the suite and installed CLI checks on Ubuntu 24.04, Windows Server 2025 and macOS 15 Intel. Additional shell examples run only on Ubuntu.

[MIT License](LICENSE)
