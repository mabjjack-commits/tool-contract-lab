# When a JSON number changes the verdict

[简体中文](README.zh-CN.md) · [Product guide](../README.md) · [Saved result](result.json)

Is `1.0000000000000000000000000001` an integer? The last digit matters. With the original JSON text, Tool Contract Lab and the exact reference both reject this value as an integer. Python's default JSON decoder rounds it to `1.0`, which passes.

This optional experiment compares the standalone schema importer and input validator of [Tool Contract Lab 0.2.2](https://github.com/mabjjack-commits/tool-contract-lab/tree/01b665cf126bcb0eb6944ed8dc97f53b91f880a7) with [python-jsonschema 4.26.0](https://python-jsonschema.readthedocs.io/en/v4.26.0/validate/) on a fixed synthetic corpus. The local dialect is `tool-contract/v1`. Agreement here gives no assurance of full [JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12/json-schema-validation) support.

## Reproduce in a checkout

Use a fresh virtual environment with CPython 3.12. From the repository root on Unix, run the following setup once. Only installation requires PyPI. The lock includes hashes for all six packages and requires matching wheels.

```sh
python3.12 -Im venv .local/reference
.local/reference/bin/python -Im pip --isolated --disable-pip-version-check install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r reference/requirements.txt
.local/reference/bin/python -Im pip --isolated --disable-pip-version-check check
```

Run offline after setup. The first command prints JSON to stdout. The second reruns the comparison, checks the saved snapshot and exercises failure cases.

```sh
.local/reference/bin/python -IB reference/compare.py
.local/reference/bin/python -IB reference/verify.py -v
```

The comparison accepts no arguments. Exit 0 means all checks completed successfully, 1 indicates a failed check or usage, and 2 indicates an unexpected error such as a missing package. Errors go to stderr. Running it leaves the fixtures and saved result untouched. Only trusted, checked-in synthetic files are in scope. The script invokes the checkout via `python -E -BS -m tool_contract_lab` without third-party site packages. The optional directory stays outside the wheel, source distribution and standard test suite.

## What was measured

The captured run used CPython 3.12.15. [shared.json](shared.json) stores the actual schema and instance tokens as strings. IDs such as `integer.invalid.6` refer to a group, expected status and one-based position. The report records the package pins and SHA-256 of both fixture files with LF line endings.

| Measurement | Observed |
| --- | --- |
| Shared inputs across 12 schemas | 78 agreements, 31 valid and 47 invalid |
| Same inputs with all CLI labels inverted | 78 unchanged verdicts, each batch exits 1 |
| Default Python decoding of schemas and instances | 11 verdicts differ from exact decoding |
| Invalid declarations rejected by both | 8 |
| Pass the draft meta-schema but rejected locally | 13 |
| Additional importer misuse checks | 8 rejected, exit 2 and empty stdout |

The shared inputs cover all seven single types, scalar enums, inclusive minimum and maximum, string lengths in Unicode code points, homogeneous arrays and their lengths, object properties, required fields and boolean extra-field policies. Examples include empty keys, slashes and tildes, supplementary characters, combining marks and joined emoji.

For each shared schema the script runs `Draft202012Validator.check_schema`, then the real `import schema` CLI with an explicit null output schema. It compares the converted constraints recursively, distinguishing booleans from numbers. Each reference verdict must agree with its fixture label and both `check --json` passes must report the same `baseline.status` for that ID. Inverted labels test that the CLI computes its own verdict. The output schema is a placeholder for import and is checked for preservation only.

## Two decoders, one unmodified validator

Both schema bounds and instance tokens are parsed directly from JSON text. Mathematical integers become Python `int`, including `1.0` and `1e999`. All other finite numbers remain exact `Decimal` values. This avoids passing through binary floating point. The pinned validator rejects a raw `Decimal("1.0")` for `integer`, even though the draft includes numbers with zero fractional part. The script checks this assumption explicitly.

| Schema condition | JSON instance | Exact | Default decoder |
| --- | --- | --- | --- |
| Integer | `1.0000000000000000000000000001` | Reject | Accept |
| Number enum containing `0.3` | `0.30000000000000001` | Reject | Accept |
| Integer ≥ `9007199254740993` | `9007199254740993.0` | Accept | Reject |
| Number ≥ `1e-999` | `0` | Reject | Accept |

The diagnostic pass uses plain `json.loads` for both sides of the reference comparison. Integer tokens normally keep full precision. Fractional and exponent tokens can round, underflow to zero or overflow to infinity. These differences arise before validation. The diagnostic never supplies expected labels. The test reader has its own bounds of 128 characters and absolute decimal tuple exponent 1200, deliberately wide enough for the two out-of-range declarations.

## Where the dialect stops

[rejected.json](rejected.json) separates four outcomes. Every local rejection must have the expected error code, exit 2 and no contract on stdout.

- **Invalid (8)** includes a bad type, malformed or repeated required names, invalid bounds, a non-array enum and invalid additional-properties syntax. The reference must raise `SchemaError`.
- **Unsupported (7)** covers boolean schemas, type unions, arrays without `items`, `format`, `pattern`, nested `multipleOf` and an explicit `$schema` tag.
- **Stricter local rules (4)** require declared required names, ordered bounds and unique type-matching enum values. A reversed interval can pass the meta-schema and still admit no number.
- **Resource limits (2)** exercise a 97-character token and exponent −1000. The product permits at most 96 characters and absolute decimal tuple exponent 999.

The last three categories pass the reference meta-schema. This says nothing about satisfiability. The reference accepts `"abc"` for email by default and rejects it with `FormatChecker`. The importer rejects the keyword itself. The eight separate misuse probes cover missing outputs, repeated options, duplicate keys, non-finite constants, malformed JSON and an unresolved local reference. No external references are fetched. This exercise makes no claims about provider behavior, tool execution, static compatibility analysis or generated probes.
