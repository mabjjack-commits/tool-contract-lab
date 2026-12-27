"""Run python -I ci/smoke.py in a clean checkout with CPython 3.11–3.13.

Only the hashed build tools need network access. For a local wheelhouse set
PIP_NO_INDEX=1 and PIP_FIND_LINKS to its absolute path before running.
"""
import configparser
import json
import os
import subprocess
import sys
import tempfile
import venv
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "Scripts/python.exe" if os.name == "nt" else "bin/python"


def install(work):
    builder, runtime = work / "builder", work / "runtime"
    venv.create(builder, with_pip=True)
    venv.create(runtime, with_pip=False)
    python = builder / PYTHON
    pip = [python, "-I", "-m", "pip", "--disable-pip-version-check"]
    subprocess.run([*pip, "install", "--only-binary=:all:", "--require-hashes",
                    "--force-reinstall", "-r", ROOT / "ci/build.txt"], check=True)
    os.environ.update(PIP_NO_INDEX="1", SOURCE_DATE_EPOCH="946684800")
    # By default build produces an sdist, then builds the wheel from that sdist.
    subprocess.run([python, "-I", "-m", "build", "--no-isolation",
                    "--outdir", work, ROOT], check=True)
    wheel, = work.glob("*-py3-none-any.whl")
    target = [*pip, "--python", runtime / PYTHON]
    subprocess.run([*target, "install", "--no-index", "--no-deps", wheel], check=True)
    subprocess.run([*target, "check"], check=True)
    return runtime / ("Scripts/tool-contract-lab.exe" if os.name == "nt"
                      else "bin/tool-contract-lab")


def smoke(work):
    cli = install(work)

    def run(*args, code=0):
        p = subprocess.run([cli, *args], cwd=work, capture_output=True, timeout=30)
        if p.returncode != code:
            raise AssertionError((args, p.returncode, p.stderr[:500], p.stdout[:500]))
        return p

    cfg = configparser.ConfigParser()
    cfg.read(ROOT / "setup.cfg", encoding="utf-8")
    version = run("--version").stdout.decode().strip()
    assert version == "tool-contract-lab " + cfg["metadata"]["version"]
    examples = ROOT / "examples"
    diff = run("diff", examples / "v1.json", examples / "v2.json",
               examples / "cases.json", "--json", code=1)
    assert json.loads(diff.stdout)["summary"]["broken"] == 3

    mcp = ROOT / "docs" / "mcp"
    for stage in ("before", "after"):
        converted = run("import", "mcp", mcp / (stage + ".json"),
                        "--outputs", mcp / "outputs.json")
        (work / (stage + ".json")).write_bytes(converted.stdout)
    probes = run("probe", "before.json", mcp / "seeds.json")
    (work / "probes.json").write_bytes(probes.stdout)
    run("check", "before.json", "probes.json")
    delta = run("diff", "before.json", "after.json", "probes.json",
                "--gate", "observed", "--json", code=1)
    summary = json.loads(delta.stdout)["summary"]
    assert summary["broken"] == summary["newly_accepted"] == 1

    # Adjacent coefficients beyond Decimal's default precision also tie as floats.
    bound = "0.1" + "0" * 27 + "1"
    above = bound[:-1] + "2"
    schema = work / "schema.json"
    schema.write_text('{"type":"number","maximum":' + bound + '}', encoding="ascii")
    (work / "outputs.json").write_text('{"t":{"type":"null"}}', encoding="ascii")
    args = ("import", "schema", schema, "--name", "t", "--outputs", "outputs.json")
    converted = run(*args)
    contract = json.loads(converted.stdout, parse_float=Decimal)
    assert contract["tools"]["t"]["input"]["maximum"] == Decimal(bound)
    (work / "contract.json").write_bytes(converted.stdout)
    (work / "cases.json").write_text(
        '[{"id":"at","tool":"t","side":"input","value":' + bound + '0},'
        '{"id":"over","tool":"t","side":"input","expect":"invalid","value":' + above + '}]',
        encoding="ascii")
    report = json.loads(run("check", "contract.json", "cases.json", "--json").stdout)
    assert report["inputs"]["baseline"] == json.loads(converted.stderr)["fingerprint"]
    assert report["cases"][1]["baseline"]["issues"][0]["code"] == "maximum"
    schema.write_text('{"type":"number","maximum":1e1000}', encoding="ascii")
    rejected = run(*args, code=2)
    assert not rejected.stdout and json.loads(rejected.stderr)["error"]["code"] == "number_limit"
    print(version, "installed CLI OK: exits 0/1/2, decimal boundary, fingerprint, exponent limit")


if __name__ == "__main__":
    os.environ.pop("PYTHONPATH", None)
    with tempfile.TemporaryDirectory() as directory:
        smoke(Path(directory))
