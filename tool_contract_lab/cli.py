"""CLI entry point. Files are data, never instructions."""

import argparse
import json
import sys

from .data import Problem, fingerprint, load
from .probe import generate
from .report import analyze, error_report, human
from .schema import cases, contract


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Problem("usage", message[:512])


def parser():
    root = Parser(prog="tool-contract-lab", allow_abbrev=False,
                  description="Check local JSON snapshots of tool arguments and results.")
    root.add_argument("--version", action="version", version="%(prog)s 0.1.0")
    modes = root.add_subparsers(dest="mode", required=True)
    for mode, help_text in (("check", "validate labeled examples"),
                            ("diff", "compare versions and optionally check examples")):
        cmd = modes.add_parser(mode, help=help_text, allow_abbrev=False)
        cmd.add_argument("baseline", help="tool-contract/v1 JSON file")
        if mode == "diff":
            cmd.add_argument("candidate", help="proposed tool-contract/v1 file")
            cmd.add_argument("--gate", choices=("strict", "observed"), default="strict",
                             help="observed allows static risks (default: strict)")
            cmd.add_argument("cases", nargs="?", help="optional JSON example array")
        else:
            cmd.set_defaults(gate="strict")
            cmd.add_argument("cases", help="JSON example array")
        cmd.add_argument("--json", action="store_true", help="emit one machine-readable report")
    probe = modes.add_parser("probe", help="generate boundary cases as JSON", allow_abbrev=False)
    probe.set_defaults(json=False)
    probe.add_argument("baseline", help="tool-contract/v1 JSON file")
    probe.add_argument("cases", help="array of valid, unlabeled seeds")
    return root


def run(args):
    if args.mode == "diff" and args.gate == "observed" and args.cases is None:
        raise Problem("usage", "The observed gate requires a cases file")
    inputs = {}

    def read(role, parse):
        try:
            value = load(getattr(args, role))
            parsed = parse(value)
            inputs[role] = fingerprint(value)
            return parsed
        except Problem as error:
            error.detail["source"] = role
            raise

    old = read("baseline", contract)
    new = read("candidate", contract) if args.mode == "diff" else None
    rows = read("cases", lambda data: cases(data, old)) if args.cases is not None else []
    if args.mode == "probe":
        return generate(old, rows)
    return analyze(inputs, old, new, rows, args.gate)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    as_json = "--json" in argv
    args = None
    try:
        args = parser().parse_args(argv)
        as_json = args.json
        report = run(args)
    except Problem as error:
        report = error_report(error)
    if args and args.mode == "probe":
        if isinstance(report, str):
            print(report)
            return 0
        print(human(report), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, sort_keys=True) if as_json else human(report))
    return report["exit"]
