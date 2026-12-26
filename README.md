# Tool Contract Lab

[简体中文](README.zh-CN.md) · Python 3.9+ · MIT · zero runtime dependencies

Catch a renamed argument, a missing result field or a newly accepted negative example before wiring a tool into an agent. **Tool Contract Lab** compares local JSON contracts with synthetic input and output snapshots. It never runs tools, resolves references, executes configuration, contacts a model or opens a network connection.

## Try it in a checkout

No installation is needed. Run from the project root.

```sh
python3 -m tool_contract_lab check examples/v1.json examples/cases.json
python3 -m tool_contract_lab diff examples/v1.json examples/v2.json examples/cases.json
```

The first command passes all eight examples. The second intentionally exits **1**. In this fictional seed tray planner, version 2 rejects sage, limits tray size to 16, permits zero cells and caps the result at three rows. The new `pending` state could surprise a client that only handles `held` and `ready`.

```text
diff | FAIL | gate=strict
cases=8  baseline_mismatches=0  broken=3  newly_accepted=1  unknown_cases=0  potential=4  unsupported=0
```

The four potential risks are static findings. They may overlap with observed changes. Inspect the affected examples and the schema paths before deciding whether to change the agent or the contract.

For an installed command, run `python3 -m pip install --no-index --no-deps path/to/tool_contract_lab-0.1.0-py3-none-any.whl` in a virtual environment with a local wheel. Replace `python3 -m tool_contract_lab` below with `tool-contract-lab`. To build a wheel offline, use an environment with pip, setuptools 58+ and wheel already installed.

```sh
python3 -m pip wheel --no-index --no-build-isolation --no-deps -w dist .
python3 -m unittest discover -s tests -v
```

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

`check` and `diff` print a human report by default. Append `--json` for one `tool-report/v1` object on stdout, including on failure. The `result` is `pass`, `fail`, `unknown` or `error`. Errors have an `error` object with a code, path, message and source when known. Other reports include counts, per-example verdicts, static findings, unsupported paths and SHA-256 fingerprints. Example issue paths are JSON Pointers relative to the value, static paths relative to the side schema, unsupported paths relative to the contract. The empty pointer is the root.

Fingerprints use ASCII-escaped compact JSON, sorted object keys, normalized decimal numbers and preserved array order. They ignore file paths and whitespace. The report digest excludes itself and includes the selected gate and input digests. Changing an array's order, even an enum, can change a digest. Reports omit raw snapshot values but can reveal field names, IDs and limits. Use synthetic data only.

## Generate boundary probes

```sh
python3 -m tool_contract_lab probe examples/v1.json examples/seeds.json > probes.json
python3 -m tool_contract_lab check examples/v1.json probes.json
python3 -m tool_contract_lab diff examples/v1.json examples/v2.json probes.json --json
```

Start with valid examples **without** an `expect` key. The generator validates seeds once, then assigns expectations by construction without consulting verdicts on generated examples. It keeps each seed and tries wrong types, missing fields, forbidden extras, selected array lengths, the first array item, and bounds inside present properties. Numeric probes use a unit step for bounds of magnitude at most 10¹² with decimal exponent at least −12, skipping fractional integer bounds. String probes use bounds up to 512. Enum-constrained edges are skipped for positive mutations. This deterministic sample is deliberately incomplete. Keep the generated file fixed when comparing versions. Success writes the array to stdout, generation errors use stderr and exit 2.

## Resource limits and provenance

Each UTF-8 regular file is limited to 512 KiB, 48 nested containers, 20,000 JSON values, 8,192 code points per string and 128 per key. Number tokens are limited to 96 characters and absolute decimal tuple exponent 999. Duplicate keys (including escaped equivalents), nonfinite numbers and unpaired surrogates reject the file.

Each contract supports up to 64 tools, 16 schema levels, 64 properties per object and 128 unsupported findings. A suite contains 1–256 examples. A run has 200,000 validation steps, counting visited schemas, enumerations and object fields. Reports reserve 1 MiB, showing six issues per verdict and 128 static findings with explicit overflow flags and full static counts. Generation respects the same file and case limits.

All fixtures were written for this project. No model outputs, production logs, account data or external datasets are needed. The included workflow runs the standard library suite and CLI smoke checks on a standard Ubuntu runner for public repositories only.

[MIT License](LICENSE)
