"""Bounded UTF-8 JSON loading and deterministic decimal fingerprints."""

import hashlib
import json
import os
import stat
from decimal import Decimal, InvalidOperation

MAX_FILE = 512 * 1024
MAX_DEPTH = 48
MAX_NODES = 20000
MAX_STRING = 8192
MAX_KEY = 128
MAX_NUMBER_CHARS = 96


class Problem(Exception):
    def __init__(self, code, message, path=""):
        super().__init__(message)
        self.detail = dict(code=code, message=message, path=path)


def pointer(parent, token):
    return parent + "/" + str(token).replace("~", "~0").replace("/", "~1")


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Problem("duplicate_key", "Repeated object key " + repr(key[:80]))
        result[key] = value
    return result


def _number(token):
    if len(token) > MAX_NUMBER_CHARS:
        raise Problem("number_limit", f"Number exceeds {MAX_NUMBER_CHARS} characters")
    try:
        value = Decimal(token)
    except InvalidOperation:
        raise Problem("number_limit", "Number outside decimal range") from None
    if abs(value.as_tuple().exponent) > 999:
        raise Problem("number_limit", "Absolute decimal tuple exponent exceeds 999")
    return value


def _nonfinite(token):
    raise Problem("nonfinite", "Non-finite numbers are forbidden")


def _depth(text):
    # Reject excessive nesting before entering the recursive JSON decoder.
    depth = 0
    quoted = escaped = False
    for char in text:
        if escaped:
            escaped = False
        elif quoted and char == "\\":
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted:
            if char in "[{":
                depth += 1
                if depth > MAX_DEPTH:
                    raise Problem("depth_limit", "JSON nesting exceeds 48")
            elif char in "]}":
                depth -= 1


def _string(value, limit, path):
    if len(value) > limit:
        raise Problem("string_limit", f"String exceeds {limit} code points", path)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise Problem("unicode", "Unpaired surrogate", path) from None


def _walk(value, path=""):
    yield None
    if isinstance(value, dict):
        for key, child in value.items():
            _string(key, MAX_KEY, path)
            yield from _walk(child, pointer(path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, pointer(path, index))
    elif isinstance(value, str):
        _string(value, MAX_STRING, path)


def decode(raw):
    if len(raw) > MAX_FILE:
        raise Problem("size_limit", "File exceeds 512 KiB")
    try:
        text = raw.decode("utf-8")
        _depth(text)
        value = json.loads(text, object_pairs_hook=_object, parse_int=_number,
                           parse_float=_number, parse_constant=_nonfinite)
    except UnicodeDecodeError:
        raise Problem("encoding", "Expected UTF-8") from None
    except json.JSONDecodeError as error:
        raise Problem("json", f"{error.msg} at {error.lineno}:{error.colno}") from None
    except RecursionError:
        raise Problem("depth_limit", "Excessive JSON nesting") from None
    for count, _ in enumerate(_walk(value), 1):
        if count > MAX_NODES:
            raise Problem("node_limit", "More than 20000 JSON values")
    return value


def load(path):
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            raise Problem("file_type", "Expected a regular file")
        with open(path, "rb", opener=_open_regular) as source:
            return decode(source.read(MAX_FILE + 1))
    except OSError as error:
        raise Problem("io", error.strerror or "Cannot read file") from None


def _open_regular(path, flags):
    fd = os.open(path, flags | getattr(os, "O_NONBLOCK", 0))
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise Problem("file_type", "Expected a regular file")
    return fd


def decimal_text(value):
    """Exact normalized representation without the ambient Decimal precision."""
    if value.is_zero():
        return "0"
    sign, digits, exponent = value.as_tuple()
    coefficient = "".join(map(str, digits))
    short = coefficient.rstrip("0")
    scale = exponent + len(coefficient) - len(short)
    if 0 <= scale and len(short) + scale <= 20:
        return ("-" if sign else "") + short + "0" * scale
    return ("-" if sign else "") + short + ("e" + str(scale) if scale else "")


def canonical(value, *, normalize=True):
    if isinstance(value, dict):
        return "{" + ",".join(
            canonical(k) + ":" + canonical(value[k], normalize=normalize) for k in sorted(value)
        ) + "}"
    if isinstance(value, list):
        return "[" + ",".join(canonical(v, normalize=normalize) for v in value) + "]"
    if isinstance(value, Decimal):
        if normalize:
            return decimal_text(value)
        text = str(value)
        if len(text) <= MAX_NUMBER_CHARS:
            return text
        # Scientific notation may add a decimal point, a plus sign and a
        # longer exponent. Preserve the tuple, including coefficient zeros.
        sign, digits, exponent = value.as_tuple()
        coefficient = ("-" if sign else "") + "".join(map(str, digits))
        return coefficient + (f"e{exponent}" if exponent else "")
    return json.dumps(value, ensure_ascii=True, allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode("ascii")).hexdigest()


class Budget:
    def __init__(self):
        self.remaining = 200000

    def spend(self, steps=1):
        self.remaining -= steps
        if self.remaining < 0:
            raise Problem("work_limit", "Validation exceeded 200000 steps")
