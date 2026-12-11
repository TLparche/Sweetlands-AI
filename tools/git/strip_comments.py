import ast
import io
import re
import sys
import tokenize
import tomllib
from bisect import bisect_right
from pathlib import Path

from strip_common import Edits, block_cut, line_end, quoted, until
from web_comments import css_source, html, javascript


def python_source(edits):
    source = edits.source
    tree = ast.parse(source)
    lines = source.split("\n")
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)

    def offset(row, byte_column):
        prefix = lines[row - 1].encode("utf-8")[:byte_column]
        return starts[row - 1] + len(prefix.decode("utf-8"))

    docs = {}
    scopes = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    for scope in ast.walk(tree):
        if (
            not isinstance(scope, scopes)
            or ast.get_docstring(scope, clean=False) is None
        ):
            continue
        doc = scope.body[0]
        start = offset(doc.lineno, doc.col_offset)
        end = offset(doc.end_lineno, doc.end_col_offset)
        semicolon = re.match(r"[ \t]*;[ \t]*", source[end:])
        if semicolon:
            end += semicolon.end()
        replacement = (
            "pass" if len(scope.body) == 1 and not isinstance(scope, ast.Module) else ""
        )
        edits.cut(start, end, replacement + "\n" * source.count("\n", start, end))
        docs[start] = end
    doc_starts = sorted(docs)
    metadata = set()
    for match in re.finditer(
        r"^# /// script\n(?:#(?: [^\n]*)?\n)*?^# ///[ \t]*$", source, re.MULTILINE
    ):
        metadata.update(
            range(
                source.count("\n", 0, match.start()) + 1,
                source.count("\n", 0, match.end()) + 2,
            )
        )
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type not in (
            tokenize.COMMENT,
            tokenize.STRING,
            tokenize.FSTRING_MIDDLE,
        ):
            continue
        row, col = token.start
        start = starts[row - 1] + col
        end = starts[token.end[0] - 1] + token.end[1]
        idx = bisect_right(doc_starts, start) - 1
        if idx >= 0 and start < docs[doc_starts[idx]]:
            continue
        if (
            token.type != tokenize.COMMENT
            or row in metadata
            or (row == 1 and start == 0 and token.string.startswith("#!"))
            or (
                row <= 2
                and not lines[row - 1][:col].strip()
                and re.match(r"#.*?coding[:=][ \t]*[-\w.]+", token.string)
            )
            or re.match(r"#\s*(?:type:|noqa\b|pragma\b|fmt:)", token.string)
        ):
            edits.keep(start, end)
        else:
            edits.cut(start, end)


LUA_LONG = re.compile(r"\[(=*)\[")


def lua_source(edits):
    source = edits.source
    pos = 0
    while pos < len(source):
        if source[pos] in "\"'":
            pos = edits.keep(
                pos, quoted(source, pos, source[pos], multiline=False, lua=True)
            )
            continue
        comment = source.startswith("--", pos)
        long = LUA_LONG.match(source, pos + 2 if comment else pos)
        if long:
            end = until(source, long.end(), "]" + long[1] + "]")
            pos = block_cut(edits, pos, end) if comment else edits.keep(pos, end)
        elif comment:
            pos = edits.cut(pos, line_end(source, pos))
        else:
            pos += 1


def toml_source(edits):
    source = edits.source
    pos = 0
    while pos < len(source):
        char = source[pos]
        if char == "#":
            pos = edits.cut(pos, line_end(source, pos))
        elif char in "\"'":
            delimiter = char * 3 if source.startswith(char * 3, pos) else char
            end = quoted(source, pos, delimiter, escapes=char == '"')
            if len(delimiter) == 3:
                while end < len(source) and source[end] == char:
                    end += 1
            pos = edits.keep(pos, end)
        else:
            pos += 1


BLOCK_HEADER = re.compile(r"[|>]([1-9]?[+-]?|[+-][1-9])(?:[ \t]+(?:#[^\n]*)?)?(?=\n|$)")


def yaml_scalar_end(source, pos, base, indent):
    required = base + indent if indent else None
    while pos < len(source):
        end = line_end(source, pos)
        value = source[pos:end]
        if value.strip(" "):
            spaces = len(value) - len(value.lstrip(" "))
            if required is None:
                required = max(base + 1, spaces)
            if spaces < required:
                break
        pos = min(end + 1, len(source))
    return pos


def yaml_source(edits):
    source = edits.source
    pos = 0
    scalar_start = True
    flow = 0
    while pos < len(source):
        char = source[pos]
        if char in "\n \t":
            if char == "\n":
                scalar_start = True
            pos += 1
        elif char == "#" and (pos == 0 or source[pos - 1].isspace()):
            pos = edits.cut(pos, line_end(source, pos))
        elif scalar_start and char in "\"'":
            end = quoted(source, pos, char, escapes=char == '"', doubled=char == "'")
            pos = edits.keep(pos, end)
            scalar_start = False
        elif (
            scalar_start
            and char in "|>"
            and (header := BLOCK_HEADER.match(source, pos))
        ):
            line_start = source.rfind("\n", 0, pos) + 1
            prefix = source[line_start:pos]
            base = len(prefix) - len(prefix.lstrip(" "))
            for dash in re.finditer(r"^[ ]*(?:-[ ]+)+", prefix):
                if prefix[dash.end() :].strip():
                    base = dash.end()
            marker = header[1].strip("+-")
            end = header.end()
            comment = source.find("#", pos, end)
            if comment >= 0:
                edits.cut(comment, end)
            start = min(end + 1, len(source))
            pos = yaml_scalar_end(source, start, base, int(marker or 0))
            if pos > start:
                edits.keep(start, pos - 1 if source[pos - 1] == "\n" else pos)
            scalar_start = True
        else:
            if char in "[{" and scalar_start:
                flow += 1
                scalar_start = True
            elif flow and char in "]}":
                flow -= 1
                scalar_start = False
            elif (
                char == ","
                and flow
                or char in ":-?"
                and (
                    pos + 1 == len(source)
                    or source[pos + 1].isspace()
                    or flow
                    and source[pos + 1] in "\"'[{"
                )
            ):
                scalar_start = True
            elif scalar_start and char in "!&":
                pos = re.compile(r"\S+").match(source, pos).end()
                continue
            else:
                scalar_start = False
            pos += 1


PROCESSORS = {
    ".py": python_source,
    ".lua": lua_source,
    ".toml": toml_source,
    ".yml": yaml_source,
    ".yaml": yaml_source,
    ".css": css_source,
    ".js": javascript,
    ".mjs": javascript,
    ".cjs": javascript,
    ".html": html,
}


def strip(path, raw):
    suffix = Path(path).suffix.lower()
    encoding = (
        tokenize.detect_encoding(io.BytesIO(raw).readline)[0]
        if suffix == ".py"
        else "utf-8"
    )
    source = raw.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
    edits = Edits(source)
    PROCESSORS[suffix](edits)
    result = edits.render()
    if suffix == ".py":
        compile(result, "<clean>", "exec")
    elif suffix == ".toml":
        tomllib.loads(source)
        tomllib.loads(result)
    return result.encode(encoding)


if __name__ == "__main__":
    try:
        sys.stdout.buffer.write(strip(sys.argv[1], sys.stdin.buffer.read()))
    except (ValueError, SyntaxError, tokenize.TokenError, LookupError, RecursionError):
        sys.exit("clean filter rejected the input")
