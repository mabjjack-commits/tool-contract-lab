"""Conservative subset checks. A risk need not have a realizable witness."""

from .data import canonical, pointer
from .schema import BOUNDS, SIDES, fits


def narrowing(source, target, path=""):
    """Where could target reject a value allowed by source?"""
    before, after = source["type"], target["type"]
    if not fits(before, after):
        yield "type", path + "/type", f"{before} to {after}"
        return

    if "enum" in target:
        if "enum" not in source:
            yield "enum_added", path + "/enum", "Only listed values accepted"
        elif set(map(canonical, source["enum"])) - set(map(canonical, target["enum"])):
            yield "enum_removed", path + "/enum", "An allowed choice disappeared"

    if before in BOUNDS:
        low, high = BOUNDS[before]
        for key in (low, high):
            if key not in target:
                continue
            new = target[key]
            if (key not in source or
                    (new > source[key] if key == low else new < source[key])):
                old = canonical(source[key]) if key in source else "unbounded"
                yield "tighter_bound", path + "/" + key, f"{old} to {canonical(new)}"

    if before == "array":
        yield from narrowing(source["items"], target["items"], path + "/items")
    elif before == "object":
        left, right = source.get("properties", {}), target.get("properties", {})
        was_open = source.get("additionalProperties", True)
        now_open = target.get("additionalProperties", True)
        if was_open and not now_open:
            yield "closed", path + "/additionalProperties", "Extra fields now rejected"
        pp = path + "/properties"
        for key in sorted(set(target.get("required", [])) - set(source.get("required", []))):
            yield "now_required", pointer(pp, key), "Field became mandatory"
        if not now_open:
            for key in sorted(left.keys() - right.keys()):
                yield "field_removed", pointer(pp, key), "Field now rejected"
        if was_open:
            for key in sorted(right.keys() - left.keys()):
                yield "field_restricted", pointer(pp, key), "Formerly arbitrary extra now typed"
        for key in sorted(left.keys() & right.keys()):
            yield from narrowing(left[key], right[key], pointer(pp, key))


def risks(old, new):
    for name in sorted(old.tools):
        if name not in new.tools:
            yield dict(tool=name, side="tool", direction="old_to_new", code="removed",
                       path="", message="Tool no longer declared")
            continue
        for side in SIDES:
            if (name, side) in old.opaque or (name, side) in new.opaque:
                continue
            left, right = old.tools[name][side], new.tools[name][side]
            directions = [("old_to_new", left, right)]
            if side == "output":
                directions.append(("new_to_old", right, left))
            for direction, source, target in directions:
                for code, path, message in narrowing(source, target):
                    yield dict(tool=name, side=side, direction=direction, code=code,
                               path=path, message=message)
