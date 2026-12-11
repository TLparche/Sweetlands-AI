import math
import re

_ESCAPE = re.compile(r'["\\\x00-\x1f\x7f]')
_CHUNK = 256


def quote(value: str) -> str:
    def escape(match):
        char = match[0]
        if char in {'"', "\\"}:
            return "\\" + char
        return f"\\{ord(char):03d}"

    return '"' + _ESCAPE.sub(escape, value) + '"'


def _expression(value):
    if value is None:
        return "nil", 1
    if isinstance(value, bool):
        return ("true" if value else "false"), 1
    if isinstance(value, int):
        return str(value), 1
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Lua data requires finite numbers")
        return repr(value), 1
    if isinstance(value, str):
        return quote(value), 1

    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("expected string keys")
        items = ((quote(key), value[key]) for key in sorted(value))
    elif isinstance(value, (list, tuple)):
        items = ((str(i), item) for i, item in enumerate(value, 1))
    else:
        raise TypeError(f"unsupported Lua data type: {type(value).__name__}")

    groups = [[]]
    weight = 1
    for key, item in items:
        literal, cost = _expression(item)
        if groups[-1] and weight + cost + 1 > _CHUNK:
            groups.append([])
            weight = 1
        groups[-1].append(f"[{key}]={literal}")
        weight += cost + 1
    if len(groups) == 1:
        return "{" + ",".join(groups[0]) + "}", weight

    parts = ["(function()", "local t = {}"]
    for group in groups:
        parts.append(";(function()")
        parts.extend("t" + field for field in group)
        parts.append("end)()")
    parts.extend(["return t", "end)()"])
    return "\n".join(parts), 1


def lua_literal(value) -> str:
    return _expression(value)[0]
