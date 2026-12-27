"""CLI entry point. Files are data, never instructions."""

import argparse
import json
import sys

from .data import Problem, fingerprint, load
from .importer import FORMATS, convert
from .probe import Coverage, generate
from .report import analyze, error_report, human
from .schema import cases, contract


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Problem("usage", message[:512])


class Once(argparse.Action):
    """Use None for absence so even an explicit default counts as an occurrence."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error(f"Repeated {option_string}")
        setattr(namespace, self.dest, self.const if self.nargs == 0 else values)


def parser():
    root = Parser(prog="tool-contract-lab", allow_abbrev=False,
                  description="Check local JSON snapshots of tool arguments and results.")
    root.add_argument("--version", action="version", version="%(prog)s 0.3.0")
    modes = root.add_subparsers(dest="mode", required=True)
    for mode, help_text in (("check", "validate labeled examples"),
                            ("diff", "compare versions and optionally check examples")):
        cmd = modes.add_parser(mode, help=help_text, allow_abbrev=False)
        cmd.add_argument("baseline", help="tool-contract/v1 JSON file")
        if mode == "diff":
            cmd.add_argument("candidate", help="proposed tool-contract/v1 file")
            cmd.add_argument("--gate", action=Once, choices=("strict", "observed"),
                             help="observed allows static risks (default: strict)")
            cmd.add_argument("cases", nargs="?", help="optional JSON example array")
        else:
            cmd.set_defaults(gate="strict")
            cmd.add_argument("cases", help="JSON example array")
        cmd.add_argument("--json", action=Once, nargs=0, const=True,
                         help="emit one machine-readable report")
    probe = modes.add_parser("probe", help="generate boundary cases as JSON", allow_abbrev=False)
    probe.set_defaults(json=False)
    probe.add_argument("--coverage", action=Once, nargs=0, const=True,
                       help="write a JSON summary of skipped probes to stderr")
    probe.add_argument("baseline", help="tool-contract/v1 JSON file")
    probe.add_argument("cases", help="array of valid, unlabeled seeds")
    bridge = modes.add_parser("import", help="convert declarations to tool-contract/v1",
                              description="Write a complete contract to stdout and a JSON "
                                          "audit or error to stderr.", allow_abbrev=False)
    bridge.add_argument("format", choices=FORMATS)
    bridge.add_argument("declarations", help="local JSON declaration file")
    bridge.add_argument("--outputs", action=Once,
                        help="map tool names to output schemas (MCP: only missing outputs)")
    bridge.add_argument("--name", action=Once, help="required for a standalone schema only")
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
        coverage = Coverage()
        output = generate(old, rows, coverage)
        if args.coverage:
            print(json.dumps(coverage.report(), sort_keys=True), file=sys.stderr)
        return output
    return analyze(inputs, old, new, rows, args.gate or "strict")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    stream = sys.stdout
    args = None
    # Argument errors precede the parsed Namespace. Preserve artifact stream routing.
    mode = argv[0] if argv else None
    try:
        args = parser().parse_args(argv)
        if args.mode == "import":
            artifact, audit = convert(args.format, args.declarations, args.outputs, args.name)
            print(json.dumps(audit, sort_keys=True), file=sys.stderr)
            print(artifact)
            return 0
        as_json = args.json
        report = run(args)
    except Problem as error:
        if mode == "import":
            error.detail.setdefault("source", "cli")
            report = dict(format="tool-import/v1", result="error", error=error.detail)
            print(json.dumps(report, sort_keys=True), file=sys.stderr)
            return 2
        if args is None:
            # On parse failure, retain positional error reports on stdout
            # with no flags or a single --json. Ignore paths after --.
            options = argv[:argv.index("--")] if "--" in argv else argv
            flags = [item for item in options if item.startswith("-") and item != "-"]
            as_json = "--json" in flags
            if flags and flags != ["--json"]:
                stream = sys.stderr
        report = error_report(error)
    if mode == "probe":
        if isinstance(report, str):
            print(report)
            return 0
        print(human(report), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, sort_keys=True) if as_json else human(report),
          file=stream)
    return report["exit"]
