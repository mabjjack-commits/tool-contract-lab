"""Build labeled probes by construction, independently of the verdict engine."""

from decimal import Decimal, localcontext

from .data import Budget, MAX_FILE, Problem, canonical, decode, pointer
from .schema import BOUNDS, cases, kind
from .validate import evaluate


class Coverage:
    """Bounded record of omitted probe targets, not a coverage percentage."""

    def __init__(self):
        self.count = 0
        self.skipped = []

    def skip(self, seed, path, reason):
        self.count += 1
        if len(self.skipped) < 32:
            self.skipped.append(dict(seed=seed, path=path, reason=reason))

    def report(self):
        return dict(format="tool-probe/v1", exhaustive=False, skipped_count=self.count,
                    skipped=self.skipped, more=self.count > len(self.skipped))


def enum_candidate(schema, value):
    """Find a short, correctly typed nonmember satisfying the declared bounds."""
    t = schema["type"]
    choices = schema["enum"]
    if t == "boolean":
        alternative = not value
        if alternative not in choices:
            yield alternative
    elif t == "string":
        # Use a known valid length. Try the other length only for empty seeds.
        size = len(value) or 1
        if size <= 512 and size <= schema.get("maxLength", size):
            for char in "xyz012":
                candidate = char * size
                if candidate not in choices:
                    yield candidate
    elif t in ("integer", "number"):
        candidates = [Decimal(0), Decimal(1), Decimal(-1)]
        for key in ("minimum", "maximum"):
            if key in schema:
                candidates.append(schema[key])
        if value.copy_abs() <= 10**12 and value.as_tuple().exponent >= -12:
            with localcontext() as context:
                context.prec = 128
                candidates.extend([value - 1, value + 1])
        for candidate in candidates:
            if t == "integer" and kind(candidate) != "integer":
                continue
            if (schema.get("minimum", candidate) <= candidate <= schema.get("maximum", candidate)
                    and candidate not in choices):
                yield candidate


def mutations(schema, value, skip, path=""):
    t = schema["type"]
    if "enum" in schema:
        # A wrong type would necessarily violate this scalar enum as well.
        candidate = next(enum_candidate(schema, value), None)
        if candidate is None:
            skip(path + "/enum", "no_candidate_found")
        else:
            yield "outside-enum", "invalid", candidate
    else:
        yield "wrong-type", "invalid", False if t == "null" else None
    if t == "object":
        props = schema.get("properties", {})
        for key in sorted(schema.get("required", [])):
            changed = value.copy()
            del changed[key]
            yield "missing", "invalid", changed
        if not schema.get("additionalProperties", True):
            key = "_extra"
            while key in props:
                key += "_"
            yield "extra", "invalid", {**value, key: None}
        for key in sorted(props):
            child_path = pointer(path + "/properties", key)
            if key not in value:
                skip(child_path, "absent_property")
                continue
            for reason, label, child in mutations(props[key], value[key], skip, child_path):
                yield reason, label, {**value, key: child}
    elif t == "array":
        if schema.get("minItems", 0) > 0:
            yield "short", "invalid", value[:int(schema["minItems"]) - 1]
        if "maxItems" in schema:
            if len(value) != schema["maxItems"]:
                skip(path + "/maxItems", "seed_below_maximum")
            elif value:
                # A valid seed witnesses a valid element, including nested values.
                yield "long", "invalid", value + [value[0]]
            elif schema["items"]["type"] == "null":
                yield "long", "invalid", [None]
            else:
                skip(path + "/maxItems", "no_item_witness")
        if value:
            for reason, label, child in mutations(schema["items"], value[0], skip, path + "/items"):
                yield reason, label, [child] + value[1:]
        else:
            skip(path + "/items", "empty_array")
    elif t in BOUNDS:
        for key, delta in zip(BOUNDS[t], (-1, 1)):
            bound = schema.get(key)
            if bound is None:
                continue
            if "enum" in schema:
                # An enum member beyond this bound cannot violate the other bound.
                for member in schema["enum"]:
                    size = len(member) if t == "string" else member
                    if (delta < 0 and size < bound) or (delta > 0 and size > bound):
                        yield key + "-outside", "invalid", member
                        break
                else:
                    skip(path + "/" + key, "no_enum_witness")
                continue
            if t == "string":
                if bound > 512:
                    skip(path + "/" + key, "string_probe_limit")
                    continue
                edge = "x" * int(bound)
                if bound + delta >= 0:
                    yield key + "-outside", "invalid", "x" * (int(bound) + delta)
            else:
                if t == "integer" and kind(bound) != "integer":
                    skip(path + "/" + key, "fractional_integer_bound")
                    continue
                if bound.copy_abs() > 10**12 or bound.as_tuple().exponent < -12:
                    skip(path + "/" + key, "numeric_probe_limit")
                    continue
                with localcontext() as context:
                    context.prec = 128
                    outside = bound + delta
                yield key + "-outside", "invalid", outside
                edge = bound
            if edge != value:
                yield key + "-edge", "valid", edge


def generate(contract, seeds, coverage=None):
    if coverage is None:
        coverage = Coverage()
    if contract.opaque:
        raise Problem("unsupported", "Run check to inspect unsupported schema features")
    budget = Budget()
    chunks = []
    size = 2
    for i, row in enumerate(seeds):
        if "expect" in row or evaluate(contract, row, budget)["status"] != "valid":
            raise Problem("seed", "Expected a valid seed without an expect field", f"/{i}")
        tool, side = row["tool"], row["side"]
        schema = contract.tools[tool][side]

        def skip(path, reason):
            coverage.skip(row["id"], path, reason)

        def variants():
            yield "seed", "valid", row["value"]
            yield from mutations(schema, row["value"], skip)

        for reason, label, value in variants():
            if len(chunks) >= 256:
                raise Problem("case_count", "Too many probes, use smaller seeds")
            case_id = f"s{i+1}-{len(chunks)+1}-{reason}"
            chunk = canonical(dict(id=case_id, tool=tool, side=side, value=value,
                                   expect=label), normalize=False)
            size += len(chunk) + 2
            if size > MAX_FILE:
                raise Problem("size_limit", "Probes exceed 512 KiB, use smaller seeds")
            chunks.append(chunk)
    output = "[" + ",\n".join(chunks) + "]"
    # Validate the envelope and parser limits, but never infer labels by testing variants.
    cases(decode(output.encode("ascii")), contract)
    return output
