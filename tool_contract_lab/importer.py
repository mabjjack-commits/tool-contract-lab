"""Translate explicitly selected declarations into complete tool-contract/v1 files."""

import json
import re
from contextlib import contextmanager
from decimal import Decimal

from .data import Problem, canonical, decode, fingerprint, load, pointer
from .report import MAX_REPORT
from .schema import contract, identifier, inspect, require

FORMATS = ("openai-chat", "openai-responses", "anthropic", "schema", "mcp")
PROVIDER_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,95}")


@contextmanager
def source(role):
    """Paths in errors refer to the source file, not the transformed tree."""
    try:
        yield
    except Problem as error:
        error.detail["source"] = role
        raise


def exact(obj, required, optional, path):
    require(isinstance(obj, dict), "Expected a declaration object", path, "declaration")
    missing = required - obj.keys()
    if missing:
        raise Problem("missing_field", "Required field missing", pointer(path, min(missing)))
    unexpected = obj.keys() - required - optional
    if unexpected:
        raise Problem("unsupported_field", "Unsupported declaration field",
                      pointer(path, min(unexpected)))


def declarations(data):
    """Only a declaration, a list, or a tools-only wrapper is accepted."""
    path = ""
    if isinstance(data, dict) and "tools" in data:
        exact(data, {"tools"}, set(), path)
        data = data["tools"]
        path = "/tools"
    elif isinstance(data, dict):
        yield "", data
        return
    require(isinstance(data, list) and 1 <= len(data) <= 64,
            "Expected 1–64 tools", path, "tool_count")
    for i, item in enumerate(data):
        yield pointer(path, i), item


def annotate(obj, key, path, notes):
    if key in obj:
        location = pointer(path, key)
        require(isinstance(obj[key], str), "Expected text annotation", location, "annotation")
        require(len(notes) < 256, "More than 256 annotations in file", location,
                "annotation_limit")
        notes.append(location)


def strip_annotations(node, path, notes, depth=1):
    """Visit schema nodes only. A property literally named 'title' remains data."""
    require(depth <= 16, "Schema depth exceeds 16", path, "schema_depth")
    if not isinstance(node, dict):
        return node
    result = node.copy()
    for key in ("title", "description"):
        annotate(node, key, path, notes)
        result.pop(key, None)
    if node.get("type") == "object" and isinstance(node.get("properties"), dict):
        props = node["properties"]
        require(len(props) <= 64, "Expected up to 64 properties", path + "/properties")
        result["properties"] = {
            key: strip_annotations(props[key], pointer(path + "/properties", key),
                                   notes, depth + 1) for key in sorted(props)
        }
    if node.get("type") == "array" and "items" in node:
        result["items"] = strip_annotations(node["items"], path + "/items", notes, depth + 1)
    return result


def strict_shape(node, path, code):
    """Check the two structural prerequisites that affect OpenAI object handling."""
    if node["type"] == "object":
        props = node.get("properties", {})
        require(node.get("additionalProperties") is False,
                "OpenAI strict objects need additionalProperties=false. "
                "Declare strict=false if non-strict behavior is intended",
                path + "/additionalProperties", code)
        require(set(node.get("required", [])) == set(props),
                "All strict object properties must be required", path + "/required", code)
        for key in sorted(props):
            strict_shape(props[key], pointer(path + "/properties", key), code)
    elif node["type"] == "array":
        strict_shape(node["items"], path + "/items", code)


def schema(node, path, notes):
    def reject(code, location):
        reasons = {
            "boolean_schema": "Boolean schemas have no tool-contract/v1 representation",
            "missing_or_union_type": "Declare exactly one type per schema node",
            "unsupported_keyword": "Keyword is outside the supported subset for this type",
            "compound_enum": "Only enums over scalar values are supported",
            "missing_or_tuple_items": "Declare one items schema for all elements",
            "schema_for_extra_fields": "Only boolean additionalProperties is supported",
        }
        raise Problem("unsupported_schema", reasons.get(code, code), location)

    result = strip_annotations(node, path, notes)
    inspect(result, path, reject)
    return result


def provider(item, path, fmt, notes):
    if fmt == "openai-chat":
        exact(item, {"type", "function"}, set(), path)
        require(item["type"] == "function", "Expected function tool", path + "/type",
                "tool_type")
        item = item["function"]
        path += "/function"
    key = "input_schema" if fmt == "anthropic" else "parameters"
    required = {"name", key}
    if fmt == "openai-responses":
        required.add("type")
    exact(item, required, {"description", "strict"}, path)
    if fmt == "openai-responses":
        require(item["type"] == "function", "Expected function tool", path + "/type",
                "tool_type")
    name = item["name"]
    require(isinstance(name, str) and PROVIDER_NAME.fullmatch(name) and
            (fmt == "anthropic" or len(name) <= 64),
            "Tool name outside supported provider and local limits", path + "/name",
            "identifier")
    annotate(item, "description", path, notes)
    strict = item.get("strict", "omitted")
    require("strict" not in item or isinstance(strict, bool),
            "Only an explicit boolean strict flag is supported", path + "/strict",
            "strict_flag")
    location = path + "/" + key
    params = schema(item[key], location, notes)
    require(params["type"] == "object", "Tool parameters must be an object schema",
            location + "/type", "input_root")
    if fmt.startswith("openai-") and strict is True:
        strict_shape(params, location, "strict_shape")
    elif fmt == "openai-responses" and strict == "omitted":
        # Responses can normalize an implicit schema. Never insert constraints.
        strict_shape(params, location, "implicit_strict")
    return name, params, {"input_path": location, "strict": strict}, path + "/name"


def mcp_result(data, metadata):
    """One terminal ListToolsResult, optionally wrapped in a JSON-RPC success."""
    path = ""
    if isinstance(data, dict) and "tools" not in data:
        exact(data, {"jsonrpc", "id", "result"}, set(), "")
        require(data["jsonrpc"] == "2.0", "Expected JSON-RPC 2.0", "/jsonrpc", "rpc_version")
        token = data["id"]
        require(isinstance(token, str) or
                (isinstance(token, Decimal) and token == token.to_integral_value()),
                "Expected string or integer request ID", "/id", "rpc_id")
        data, path = data["result"], "/result"

    cache = {"resultType", "ttlMs", "cacheScope"}
    exact(data, {"tools"}, cache | {"nextCursor", "_meta"}, path)
    require("nextCursor" not in data, "Supply one complete list without a continuation",
            path + "/nextCursor", "incomplete_list")
    current = bool(cache & data.keys())
    if current:
        require(data.get("resultType") == "complete", "Expected a complete list result",
                path + "/resultType", "result_type")
        ttl = data.get("ttlMs")
        require(isinstance(ttl, Decimal) and ttl >= 0, "Expected nonnegative cache duration",
                path + "/ttlMs", "cache_hint")
        require(data.get("cacheScope") in ("public", "private"), "Expected public or private",
                path + "/cacheScope", "cache_hint")
        metadata.extend([path + "/ttlMs", path + "/cacheScope"])
    mcp_metadata(data, path, metadata)
    tools = data["tools"]
    require(isinstance(tools, list) and 1 <= len(tools) <= 64,
            "Expected 1–64 tools", path + "/tools", "tool_count")
    return tools, path + "/tools", current


def mcp_metadata(item, path, metadata):
    """Record omitted hint paths only. Never fetch icons or interpret _meta."""
    if "_meta" in item:
        require(isinstance(item["_meta"], dict), "Expected metadata object",
                path + "/_meta", "metadata")
        metadata.append(path + "/_meta")
    if "annotations" in item:
        p = path + "/annotations"
        hints = item["annotations"]
        exact(hints, set(), {"title", "readOnlyHint", "destructiveHint", "idempotentHint",
                             "openWorldHint"}, p)
        for key in sorted(hints):
            require(isinstance(hints[key], str if key == "title" else bool),
                    "Invalid annotation type", pointer(p, key), "metadata")
        metadata.append(p)
    if "icons" in item:
        p = path + "/icons"
        icons = item["icons"]
        require(isinstance(icons, list), "Expected icon list", p, "metadata")
        for i, icon in enumerate(icons):
            loc = pointer(p, i)
            exact(icon, {"src"}, {"mimeType", "sizes", "theme"}, loc)
            require(isinstance(icon["src"], str) and bool(icon["src"]) and
                    isinstance(icon.get("mimeType", ""), str) and
                    icon.get("theme", "light") in ("light", "dark") and
                    isinstance(icon.get("sizes", []), list) and
                    all(isinstance(s, str) for s in icon.get("sizes", [])),
                    "Invalid icon metadata", loc, "metadata")
        metadata.append(p)


def mcp_schema(node, path, notes, dialects, object_only, side):
    if isinstance(node, dict) and "$schema" in node:
        require(node["$schema"] == "https://json-schema.org/draft/2020-12/schema",
                "Only the 2020-12 subset is supported", path + "/$schema", "schema_dialect")
        dialects.append(path + "/$schema")
        node = node.copy()
        del node["$schema"]
    result = schema(node, path, notes)
    if object_only:
        require(result["type"] == "object", "Expected object schema for this MCP profile",
                path + "/type", side + "_root")
    return result


def mcp_inputs(data, notes, profile):
    metadata = profile["omitted_metadata"]
    items, root, current = mcp_result(data, metadata)
    profile["shape"] = "2026-07-28" if current else "2025-11-25"
    dialects = profile["explicit_2020_12"]["declarations"]
    params, origins, inline = {}, {}, {}
    for i, item in enumerate(items):
        path = pointer(root, i)
        exact(item, {"name", "inputSchema"},
              {"title", "description", "icons", "annotations", "_meta", "outputSchema"}, path)
        key = item["name"]
        identifier(key, path + "/name")
        require(key not in params, "Repeated tool name", path + "/name", "duplicate_tool")
        for field in ("title", "description"):
            annotate(item, field, path, notes)
        mcp_metadata(item, path, metadata)
        location = path + "/inputSchema"
        params[key] = mcp_schema(item["inputSchema"], location, notes, dialects, True, "input")
        origins[key] = {"input_path": location}
        if "outputSchema" in item:
            location = path + "/outputSchema"
            inline[key] = mcp_schema(item["outputSchema"], location, notes, dialects,
                                     not current, "output")
            origins[key].update(output_source="declarations", output_path=location)
    return params, origins, inline


def inputs(data, fmt, name, notes):
    if fmt == "schema":
        require(name is not None, "Standalone schemas need --name", "", "usage")
        identifier(name, "")
        return {name: schema(data, "", notes)}, {name: {"input_path": ""}}
    require(name is None, "Use --name only with schema", "", "usage")
    tools, origins = {}, {}
    for path, item in declarations(data):
        key, params, origin, name_path = provider(item, path, fmt, notes)
        require(key not in tools, "Repeated tool name", name_path, "duplicate_tool")
        tools[key] = params
        origins[key] = origin
    return tools, origins


def convert(fmt, filename, outputs, name=None):
    """Return an artifact and its audit only after the entire batch is safe to emit."""
    annotations = {"declarations": [], "outputs": []}
    inline = {}
    profile = None
    with source("declarations"):
        data = load(filename)
        if fmt == "mcp":
            require(name is None, "Use --name only with schema", "", "usage")
            profile = {"omitted_metadata": [],
                       "explicit_2020_12": {"declarations": [], "outputs": []}}
            params, origins, inline = mcp_inputs(data, annotations["declarations"], profile)
        else:
            params, origins = inputs(data, fmt, name, annotations["declarations"])
    with source("outputs"):
        if outputs is None and profile is None:
            raise Problem("missing_output", "Supply --outputs with a schema for every tool",
                          pointer("", min(params)))
        results = load(outputs) if outputs is not None else {}
        require(isinstance(results, dict) and len(results) <= 64,
                "Expected a map of up to 64 output schemas", "", "output_map")
        unmatched = results.keys() - params.keys()
        if unmatched:
            raise Problem("extra_output", "Output has no matching tool",
                          pointer("", min(unmatched)))
        tools = {}
        for key in sorted(params):
            path = pointer("", key)
            if key in inline:
                require(key not in results, "Do not override an MCP outputSchema",
                        path, "output_conflict")
                output = inline[key]
            else:
                require(key in results, "Output schema is missing" +
                        (". Supply --outputs" if profile is not None else ""), path, "missing_output")
                if profile is not None:
                    output = mcp_schema(results[key], path, annotations["outputs"],
                                        profile["explicit_2020_12"]["outputs"],
                                        profile["shape"] == "2025-11-25", "output")
                    origins[key]["output_source"] = "outputs"
                else:
                    output = schema(results[key], path, annotations["outputs"])
                origins[key]["output_path"] = path
            tools[key] = {"input": params[key], "output": output}

    with source("contract"):
        document = {"format": "tool-contract/v1", "tools": tools}
        text = canonical(document)
        # Reapply parser, size and contract limits to the actual serialized file.
        try:
            emitted = decode((text + "\n").encode("ascii"))
        except Problem as error:
            # Normalizing e.g. 10e999 to 1e1000 can cross a lexical parser limit.
            # Preserve exact decimal spelling in that case, then re-check all limits.
            if error.detail["code"] != "number_limit":
                raise
            text = canonical(document, normalize=False)
            emitted = decode((text + "\n").encode("ascii"))
        require(not contract(emitted).opaque and emitted == document,
                "Incomplete or altered contract", "", "roundtrip")

    audit = dict(format="tool-import/v1", result="converted", provider=fmt,
                 scope="declared_schemas_only", tools=origins,
                 inputs={"declarations": fingerprint(data), "outputs": fingerprint(results)},
                 omitted_annotations=annotations, fingerprint=fingerprint(document))
    if profile is not None:
        audit["mcp"] = profile
        if outputs is None:
            del audit["inputs"]["outputs"]
    with source("audit"):
        require(len(json.dumps(audit)) + 1 <= MAX_REPORT,
                "Import audit exceeds 1 MiB", "", "report_limit")
    return text, audit
