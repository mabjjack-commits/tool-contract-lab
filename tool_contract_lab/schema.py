"""The explicit tool-contract/v1 dialect. No $ref expansion or execution."""

import re
from dataclasses import dataclass
from decimal import Decimal

from .data import Problem, canonical, pointer

SIDES = ("input", "output")
NAME = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}")
BOUNDS = {
    "integer": ("minimum", "maximum"),
    "number": ("minimum", "maximum"),
    "string": ("minLength", "maxLength"),
    "array": ("minItems", "maxItems"),
}
KEYWORDS = {
    "object": {"properties", "required", "additionalProperties"},
    "array": {"items", "minItems", "maxItems"},
    "string": {"minLength", "maxLength"},
    "number": {"minimum", "maximum"},
    "integer": {"minimum", "maximum"},
    "boolean": set(),
    "null": set(),
}


def kind(value):
    if isinstance(value, Decimal):
        return "integer" if value == value.to_integral_value() else "number"
    return {str: "string", bool: "boolean", dict: "object",
            list: "array", type(None): "null"}[type(value)]


def fits(actual, expected):
    return actual == expected or (actual == "integer" and expected == "number")


def require(condition, message, path, code="schema"):
    if not condition:
        raise Problem(code, message, path)


def fields(obj, keys, path, optional=()):
    require(isinstance(obj, dict) and keys <= obj.keys() <= keys.union(optional),
            "Expected fields " + ", ".join(sorted(keys)) +
            (" and optional " + ", ".join(optional) if optional else ""),
            path, "envelope")


def identifier(value, path):
    require(isinstance(value, str) and NAME.fullmatch(value),
            "Expected an ASCII identifier (1–96 characters)", path, "identifier")


def inspect(node, path, unknown, depth=1):
    require(depth <= 16, "Schema depth exceeds 16", path, "schema_depth")
    if isinstance(node, bool):
        unknown("boolean_schema", path)
        return
    require(isinstance(node, dict), "Expected schema object", path)
    t = node.get("type")
    if "type" not in node or isinstance(t, list):
        for key in sorted(node.keys() & {"$ref", "$dynamicRef", "anyOf", "oneOf", "allOf", "not"}):
            unknown("unsupported_keyword", pointer(path, key))
        unknown("missing_or_union_type", path + "/type")
        return
    require(isinstance(t, str) and t in KEYWORDS, "Invalid type", path + "/type")
    for key in sorted(node.keys() - {"type", "enum"} - KEYWORDS[t]):
        unknown("unsupported_keyword", pointer(path, key))

    if "enum" in node:
        choices = node["enum"]
        ep = path + "/enum"
        require(isinstance(choices, list) and 1 <= len(choices) <= 64,
                "Expected 1–64 enum entries", ep)
        if t in ("object", "array") or any(isinstance(c, (list, dict)) for c in choices):
            unknown("compound_enum", ep)
        else:
            require(all(fits(kind(c), t) for c in choices),
                    "Enum values must match the declared type", ep)
            require(len({canonical(c) for c in choices}) == len(choices),
                    "Repeated enum value", ep)

    if t in BOUNDS:
        low, high = BOUNDS[t]
        for key in (low, high):
            if key in node:
                bound = node[key]
                require(isinstance(bound, Decimal), "Expected number", path + "/" + key)
                if t in ("string", "array"):
                    require(kind(bound) == "integer" and bound >= 0,
                            "Expected nonnegative integer", path + "/" + key)
        if low in node and high in node:
            require(node[low] <= node[high], "Inverted bounds", path)

    if t == "array":
        if "items" not in node or isinstance(node["items"], list):
            unknown("missing_or_tuple_items", path + "/items")
        else:
            inspect(node["items"], path + "/items", unknown, depth + 1)
    elif t == "object":
        props = node.get("properties", {})
        pp = path + "/properties"
        require(isinstance(props, dict) and len(props) <= 64,
                "Expected up to 64 properties", pp)
        required = node.get("required", [])
        require(isinstance(required, list) and len(required) <= 64 and
                all(isinstance(k, str) and k in props for k in required) and
                len(required) == len(set(required)),
                "Expected unique names of declared properties", path + "/required")
        extra = node.get("additionalProperties", True)
        if isinstance(extra, dict):
            unknown("schema_for_extra_fields", path + "/additionalProperties")
        else:
            require(isinstance(extra, bool), "Expected boolean", path + "/additionalProperties")
        for key in sorted(props):
            inspect(props[key], pointer(pp, key), unknown, depth + 1)


@dataclass
class Contract:
    tools: dict
    opaque: set
    unsupported: list


def contract(obj):
    fields(obj, {"format", "tools"}, "")
    require(obj["format"] == "tool-contract/v1", "Unknown dialect", "/format", "format")
    tools = obj["tools"]
    require(isinstance(tools, dict) and 1 <= len(tools) <= 64,
            "Expected 1–64 tools", "/tools")
    opaque, unsupported = set(), []

    for name in sorted(tools):
        tool_path = pointer("/tools", name)
        identifier(name, tool_path)
        fields(tools[name], set(SIDES), tool_path)
        for side in SIDES:
            def unknown(code, path):
                opaque.add((name, side))
                require(len(unsupported) < 128, "Too many unsupported features",
                        path, "unsupported_limit")
                unsupported.append(dict(code=code, path=path))

            inspect(tools[name][side], tool_path + "/" + side, unknown)
    return Contract(tools, opaque, unsupported)


def cases(obj, baseline):
    require(isinstance(obj, list) and 1 <= len(obj) <= 256,
            "Expected 1–256 cases", "", "case_count")
    seen = set()
    for i, row in enumerate(obj):
        p = "/" + str(i)
        fields(row, {"id", "tool", "side", "value"}, p, ("expect",))
        identifier(row["id"], p + "/id")
        identifier(row["tool"], p + "/tool")
        require(row["id"] not in seen, "Repeated case ID", p + "/id", "duplicate_id")
        seen.add(row["id"])
        require(row["tool"] in baseline.tools,
                "Undeclared baseline tool", p + "/tool", "tool")
        require(row["side"] in SIDES,
                "Expected input or output", p + "/side", "side")
        require(row.get("expect", "valid") in ("valid", "invalid"),
                "Expected valid or invalid", p + "/expect", "expect")
    return obj
