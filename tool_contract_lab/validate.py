"""Evaluate snapshots without consulting expectation labels."""

from itertools import islice

from .data import canonical, pointer
from .schema import BOUNDS, fits, kind

ISSUE_LIMIT = 6


def issues(schema, value, budget, path=""):
    budget.spend()
    actual, expected = kind(value), schema["type"]
    if not fits(actual, expected):
        yield dict(code="type", path=path, message=f"Expected {expected}, got {actual}")
        return

    if "enum" in schema:
        budget.spend(len(schema["enum"]))
        if value not in schema["enum"]:
            yield dict(code="enum", path=path, message="Outside the allowed set")

    if expected in BOUNDS:
        low, high = BOUNDS[expected]
        size = len(value) if expected in ("array", "string") else value
        for key, fails in ((low, size < schema.get(low, size)),
                           (high, size > schema.get(high, size))):
            if fails:
                limit = canonical(schema[key])
                yield dict(code=key, path=path, message=f"Expected {key} {limit}")

    if expected == "array":
        for index, item in enumerate(value):
            yield from issues(schema["items"], item, budget, pointer(path, index))
    elif expected == "object":
        props = schema.get("properties", {})
        required = schema.get("required", [])
        budget.spend(len(required) + len(value))
        for key in sorted(required):
            if key not in value:
                yield dict(code="required", path=pointer(path, key),
                           message="Missing required field")
        for key in sorted(value):
            child = pointer(path, key)
            if key in props:
                yield from issues(props[key], value[key], budget, child)
            elif not schema.get("additionalProperties", True):
                yield dict(code="additionalProperties", path=child,
                           message="Undeclared field")


def evaluate(contract, row, budget):
    tool, side = row["tool"], row["side"]
    if tool not in contract.tools:
        return dict(status="missing", issues=[
            dict(code="removed", path="", message="Tool no longer declared")])
    if (tool, side) in contract.opaque:
        return dict(status="unknown", issues=[])
    stream = issues(contract.tools[tool][side], row["value"], budget)
    found = list(islice(stream, ISSUE_LIMIT + 1))
    return dict(status="invalid" if found else "valid",
                issues=found[:ISSUE_LIMIT], more=len(found) > ISSUE_LIMIT)
