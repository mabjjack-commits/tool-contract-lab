"""Gate policy and the two presentations of the same report."""

import json

from .compare import risks
from .data import Budget, Problem, fingerprint
from .schema import SIDES
from .validate import evaluate

MAX_RISKS = 128
MAX_REPORT = 1024 * 1024


def analyze(inputs, old, new, rows, gate):
    counts = dict(cases=len(rows), baseline_mismatches=0, broken=0,
                  newly_accepted=0, unknown_cases=0, potential=0, unsupported=0)
    report = dict(format="tool-report/v1", mode="diff" if new else "check",
                  gate=gate, inputs=inputs, summary=counts, cases=[],
                  potential=[], unsupported=[])
    for source, version in (("baseline", old), ("candidate", new)):
        if version:
            report["unsupported"].extend(dict(item, source=source)
                                         for item in version.unsupported)
    counts["unsupported"] = len(report["unsupported"])
    uncovered = {(tool, side) for tool in old.tools for side in SIDES}
    budget = Budget()
    for row in rows:
        item = {k: row[k] for k in ("id", "tool", "side")}
        expected = item["expect"] = row.get("expect", "valid")
        item["baseline"] = evaluate(old, row, budget)
        before = item["baseline"]["status"]
        if before == expected == "valid":
            uncovered.discard((row["tool"], row["side"]))
        flags = item["findings"] = []
        if before != "unknown" and before != expected:
            flags.append("baseline_mismatches")
        if new:
            item["candidate"] = evaluate(new, row, budget)
            after = item["candidate"]["status"]
            if before == "valid" and after in ("invalid", "missing"):
                flags.append("broken")
            if before == "invalid" and after == "valid":
                flags.append("newly_accepted")
        else:
            after = before
        if "unknown" in (before, after):
            flags.append("unknown_cases")
        for flag in flags:
            counts[flag] += 1
        report["cases"].append(item)

    report["without_positive"] = [dict(tool=tool, side=side)
                                  for tool, side in sorted(uncovered)]

    if new:
        for risk in risks(old, new):
            counts["potential"] += 1
            if len(report["potential"]) < MAX_RISKS:
                report["potential"].append(risk)
    report["more_potential"] = counts["potential"] > MAX_RISKS

    failed = (counts["baseline_mismatches"] or counts["broken"] or
              counts["newly_accepted"] or (gate == "strict" and counts["potential"]))
    report["exit"] = 2 if counts["unsupported"] else int(bool(failed))
    report["result"] = ["pass", "fail", "unknown"][report["exit"]]
    # Enforce the same ceiling even if the human presentation is shorter.
    if len(json.dumps(report, ensure_ascii=True)) + 128 > MAX_REPORT:
        raise Problem("report_limit", "Report exceeds 1 MiB")
    report["fingerprint"] = fingerprint(report)
    return report


def error_report(error):
    return dict(format="tool-report/v1", result="error", exit=2, error=error.detail)


def quoted(value):
    # Keep controls, bidi marks, and line breaks out of the terminal.
    return json.dumps(value, ensure_ascii=True)


def human(report):
    if "error" in report:
        error = report["error"]
        source = error.get("source", "cli")
        return (f"ERROR {source} {error['code']} {quoted(error['path'])} "
                f"{quoted(error['message'])}")
    lines = [f"{report['mode']} | {report['result'].upper()} | gate={report['gate']}",
             "  ".join(f"{k}={v}" for k, v in report["summary"].items())]
    if report["without_positive"]:
        names = [x["tool"] + "." + x["side"] for x in report["without_positive"]]
        lines.append("No passing positive baseline example for " + ", ".join(names))
    for u in report["unsupported"]:
        lines.append(f"? {u['source']} {u['code']} {quoted(u['path'])}")
    for item in report["cases"]:
        state = item["baseline"]["status"]
        if "candidate" in item:
            state += " -> " + item["candidate"]["status"]
        findings = ", ".join(item["findings"]) or "ok"
        lines.append(f"{item['id']} {item['tool']}.{item['side']} "
                     f"expect={item['expect']} {state} [{findings}]")
        for source in ("baseline", "candidate"):
            verdict = item.get(source, {})
            for issue in verdict.get("issues", []):
                lines.append(f"  {source} {issue['code']} {quoted(issue['path'])} "
                             f"{issue['message']}")
            if verdict.get("more"):
                lines.append("  ... additional violations omitted")
    for risk in report["potential"]:
        lines.append(f"~ {risk['tool']}.{risk['side']} {risk['direction']} "
                     f"{risk['code']} {quoted(risk['path'])} {risk['message']}")
    if report["more_potential"]:
        lines.append("... additional static risks omitted")
    lines.append("sha256 " + report["fingerprint"])
    return "\n".join(lines)
