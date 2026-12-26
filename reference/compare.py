"""Optional offline comparison of the checked-in synthetic fixtures only."""

from collections import Counter
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUTPUTS = '{"test":{"type":"null"}}'
CODES = {"invalid": "schema", "unsupported": "unsupported_schema",
         "stricter": "schema", "limit": "number_limit"}


class Failure(Exception):
    """Report only a check name and synthetic case ID."""


def require(ok, check):
    if not ok:
        raise Failure(check)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def number(token):
    # Bounds for this test reader include the two out-of-dialect fixtures.
    require(len(token) <= 128, "test number too long")
    value = Decimal(token)
    require(value.is_finite() and abs(value.as_tuple().exponent) <= 1200,
            "non-finite or excessive test number")
    # Draft 2020-12 integers include 1.0. The stock Python type checker
    # accepts int but does not recognize Decimal('1.0') as an integer.
    return int(value) if value == value.to_integral_value() else value


def exact(raw):
    return json.loads(raw, parse_int=number, parse_float=number,
                      parse_constant=number, object_pairs_hook=unique)


def identical(a, b):
    # Python equality alone would equate True and 1.
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(identical(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(map(identical, a, b))
    return a == b


def environment():
    require(sys.flags.isolated and sys.prefix != sys.base_prefix,
            "use the reference venv with -I")
    require(sys.version_info[:2] == (3, 12), "use Python 3.12")
    pins = {}
    for line in (HERE / "requirements.txt").read_text("ascii").splitlines():
        if "==" in line:
            package, pin = line.split()[0].split("==")
            require(version(package) == pin, "reference dependency version")
            pins[package] = pin
    require(len(pins) == 6 and pins.get("jsonschema") == "4.26.0", "reference lock")
    return pins


def cli(*args):
    # No site packages, including the reference implementation, in the CLI.
    return subprocess.run([sys.executable, "-E", "-BS", "-m", "tool_contract_lab", *args],
                          cwd=ROOT, capture_output=True, timeout=12)


def convert(work, raw, *options):
    path = work / "schema.json"
    path.write_text(raw, encoding="utf8")
    return cli("import", "schema", path, "--name", "test", *options)


def reject(proc, code, label):
    require(proc.returncode == 2 and not proc.stdout, label + " rejection streams")
    audit = exact(proc.stderr)
    require(audit["format"] == "tool-import/v1" and audit["result"] == "error"
            and audit["error"]["code"] == code, label + " rejection code")


def check(work, name, rows, invert):
    # Keep numeric tokens verbatim. Only row metadata goes through dumps.
    records = []
    for key, (raw, valid) in rows.items():
        expect = "valid" if valid != invert else "invalid"
        fields = dict(id=key, tool="test", side="input", expect=expect)
        records.append(json.dumps(fields)[:-1] + ',"value":' + raw + '}')
    path = work / "cases.json"
    path.write_text("[" + ",".join(records) + "]", encoding="utf8")
    proc = cli("check", work / "contract.json", path, "--json")
    require(proc.returncode == int(invert) and not proc.stderr, name + " check exit")
    report = exact(proc.stdout)
    require(report["format"] == "tool-report/v1" and report["exit"] == int(invert)
            and report["summary"]["baseline_mismatches"] == (len(rows) if invert else 0)
            and not report["unsupported"], name + " check summary")
    require([c["id"] for c in report["cases"]] == list(rows), name + " case IDs")
    for c in report["cases"]:
        key = c["id"]
        status = "valid" if rows[key][1] else "invalid"
        require(c["baseline"]["status"] == status, key + " baseline verdict")


def shared_cases(work, validator, shared, outputs):
    from referencing import Registry

    # A registry with no retrieval callback cannot fetch remote references.
    registry = Registry()
    counts = Counter()
    changes = []
    for name, group in shared.items():
        raw = group["schema"]
        schema = exact(raw)
        validator.check_schema(schema)
        precise = validator(schema, registry=registry)
        default = validator(json.loads(raw), registry=registry)
        proc = convert(work, raw, "--outputs", outputs)
        require(proc.returncode == 0 and exact(proc.stderr)["result"] == "converted",
                name + " import")
        expected = {"format": "tool-contract/v1",
                    "tools": {"test": {"input": schema, "output": {"type": "null"}}}}
        require(identical(exact(proc.stdout), expected), name + " converted constraints")
        (work / "contract.json").write_bytes(proc.stdout)
        rows = {}
        for label in ("valid", "invalid"):
            require(group[label], name + " missing cases")
            for index, token in enumerate(group[label], 1):
                key = f"{name}.{label}.{index}"
                valid = precise.is_valid(exact(token))
                require(valid == (label == "valid"), key + " reference verdict")
                rows[key] = (token, valid)
                counts[label] += 1
                # Diagnostic only. Never use the float verdict as an oracle.
                if default.is_valid(json.loads(token)) != valid:
                    changes.append(key)
        for invert in (False, True):
            check(work, name, rows, invert)
    require(len(shared) == 12 and counts == {"valid": 31, "invalid": 47},
            "shared corpus size")
    require(len(changes) == 11, "float diagnostic count")
    return {"schemas": len(shared), "instances": sum(counts.values()), **counts,
            "exact_agreements": sum(counts.values()),
            "inverted_labels_checked": sum(counts.values()),
            "default_loads_disagreements": changes}


def declarations(work, validator, groups, outputs):
    from jsonschema.exceptions import SchemaError

    counts = {}
    for category, entries in groups.items():
        for name, raw in entries.items():
            try:
                validator.check_schema(exact(raw))
            except SchemaError:
                meta_valid = False
            else:
                meta_valid = True
            require(meta_valid == (category != "invalid"), name + " meta-schema")
            reject(convert(work, raw, "--outputs", outputs), CODES[category], name)
        counts[category] = len(entries)
    require(counts == dict(invalid=8, unsupported=7, stricter=4, limit=2),
            "declaration corpus size")
    return counts


def misuse(work, outputs):
    raw = '{"type":"integer"}'
    probes = [(raw, (), "missing_output"),
              (raw, ("--outputs", outputs, "--name=other"), "usage"),
              (raw, ("--outputs", outputs, "--outputs", outputs), "usage")]
    for text, code in [('{"type":"null","type":"integer"}', "duplicate_key"),
                       ('{"type":"number","maximum":NaN}', "nonfinite"),
                       ('{"type":"number","minimum":Infinity}', "nonfinite"),
                       ('{"type":"number",}', "json"),
                       ('{"$ref":"#/missing"}', "unsupported_schema")]:
        probes.append((text, ("--outputs", outputs), code))
    for index, (text, options, code) in enumerate(probes, 1):
        reject(convert(work, text, *options), code, f"misuse {index}")
    return len(probes)


def run():
    pins = environment()
    from jsonschema import Draft202012Validator as Draft, FormatChecker

    ver = cli("--version")
    require(ver.returncode == 0 and not ver.stderr, "CLI version")
    shared = exact((HERE / "shared.json").read_bytes())
    groups = exact((HERE / "rejected.json").read_bytes())
    email = exact(groups["unsupported"]["format"])
    require(email == {"type": "string", "format": "email"}, "email fixture")
    email_result = {
        "default": Draft(email).is_valid("abc"),
        "format_checker": Draft(email, format_checker=FormatChecker()).is_valid("abc"),
    }
    require(email_result == {"default": True, "format_checker": False}, "format assumptions")
    decimal_integer = Draft({"type": "integer"}).is_valid(Decimal("1.0"))
    require(not decimal_integer and type(exact("1.0")) is int, "Decimal integer assumption")
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        outputs = work / "outputs.json"
        outputs.write_text(OUTPUTS, encoding="ascii")
        return {
            "cli": ver.stdout.decode("ascii").strip(), "packages": pins,
            "validator": "Draft202012Validator", "scope": "shared synthetic inputs only",
            "fixtures_sha256": {f: sha256((HERE / f).read_text("ascii").encode()).hexdigest()
                                for f in ("shared.json", "rejected.json")},
            "shared": shared_cases(work, Draft, shared, outputs),
            "rejected": declarations(work, Draft, groups, outputs),
            "misuse_rejected": misuse(work, outputs),
            "email_abc": email_result,
            "raw_decimal_1_0_as_integer": decimal_integer,
        }


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 1, "no arguments expected")
        result = run()
    except Failure as error:
        print(f"Comparison failed: {error}", file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print(f"Comparison could not finish: {type(error).__name__}", file=sys.stderr)
        sys.exit(2)
    print(json.dumps(result, indent=2, sort_keys=True))
