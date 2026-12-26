"""Build labeled probes by construction, independently of the verdict engine."""

from decimal import localcontext

from .data import Budget, MAX_FILE, Problem, canonical, decode
from .schema import BOUNDS, cases, kind
from .validate import evaluate


def mutations(schema, value):
    t = schema["type"]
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
        for key in sorted(props.keys() & value.keys()):
            for reason, label, child in mutations(props[key], value[key]):
                yield reason, label, {**value, key: child}
    elif t == "array":
        if schema.get("minItems", 0) > 0:
            yield "short", "invalid", value[:int(schema["minItems"]) - 1]
        if len(value) == schema.get("maxItems"):
            yield "long", "invalid", value + [None]
        if value:
            for reason, label, child in mutations(schema["items"], value[0]):
                yield reason, label, [child] + value[1:]
    elif t in BOUNDS:
        for key, delta in zip(BOUNDS[t], (-1, 1)):
            bound = schema.get(key)
            if bound is None:
                continue
            if t == "string":
                if bound > 512:
                    continue
                edge = "x" * int(bound)
                if bound + delta >= 0:
                    yield key + "-outside", "invalid", "x" * (int(bound) + delta)
            else:
                if t == "integer" and kind(bound) != "integer":
                    continue
                # Bound + 1 must be exact and still fit the input budget.
                if bound.copy_abs() > 10**12 or bound.as_tuple().exponent < -12:
                    continue
                with localcontext() as context:
                    context.prec = 128
                    outside = bound + delta
                yield key + "-outside", "invalid", outside
                edge = bound
            if "enum" not in schema and edge != value:
                yield key + "-edge", "valid", edge


def generate(contract, seeds):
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

        def variants():
            yield "seed", "valid", row["value"]
            yield from mutations(schema, row["value"])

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
