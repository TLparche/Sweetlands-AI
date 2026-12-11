import re
from html.parser import HTMLParser

from strip_common import Edits, block_cut, quoted, until

IDENTIFIER = re.compile(r"(?:[^\W\d]|[$])[\w$\u200c\u200d]*")
NUMBER = re.compile(r"(?:\d[\w.]*|\.\d[\w.]*)")
OPERAND_AFTER = {
    "return",
    "throw",
    "case",
    "default",
    "delete",
    "void",
    "typeof",
    "new",
    "in",
    "instanceof",
    "yield",
    "await",
    "else",
    "do",
    "extends",
}
CONTROL = {"if", "for", "while", "with", "switch", "catch"}


def regex_end(source, start):
    pos = start + 1
    in_class = False
    while pos < len(source):
        char = source[pos]
        if char in "\n\r\u2028\u2029":
            break
        if char == "\\":
            pos += 2
            continue
        if char == "[":
            in_class = True
        elif char == "]":
            in_class = False
        elif char == "/" and not in_class:
            pos += 1
            while pos < len(source) and source[pos].isalpha():
                pos += 1
            return pos
        pos += 1
    raise ValueError("unterminated regexp")


def javascript(edits):
    source = edits.source

    def template(start):
        chunk = start
        pos = start + 1
        while pos < len(source):
            if source[pos] == "\\":
                pos += 2
            elif source[pos] == "`":
                return edits.keep(chunk, pos + 1)
            elif source.startswith("${", pos):
                edits.keep(chunk, pos + 2)
                pos = expression(pos + 2, nested=True)
                chunk = pos - 1
            else:
                pos += 1
        raise ValueError("unterminated template")

    def expression(pos, nested=False):
        operand = True
        previous = ""
        parens = []
        braces = 0
        while pos < len(source):
            char = source[pos]
            if char.isspace():
                pos += 1
                continue
            if source.startswith("//", pos) or (pos == 0 and source.startswith("#!")):
                end = re.compile(r"[^\r\n\u2028\u2029]*").match(source, pos).end()
                pos = (
                    edits.keep(pos, end) if source[pos] == "#" else edits.cut(pos, end)
                )
                continue
            if source.startswith("/*", pos):
                end = until(source, pos + 2, "*/")
                if (
                    any(c in source[pos:end] for c in "\u2028\u2029")
                    and "\n" not in source[pos:end]
                ):
                    pos = edits.cut(pos, end, "\n")
                else:
                    pos = block_cut(edits, pos, end)
                continue
            if char in "\"'":
                pos = edits.keep(pos, quoted(source, pos, char, multiline=False))
                operand = False
            elif char == "`":
                pos = template(pos)
                operand = False
            elif char == "/":
                if operand is None:
                    raise ValueError("ambiguous regexp after closing brace")
                if operand:
                    pos = edits.keep(pos, regex_end(source, pos))
                else:
                    pos += 1 + source.startswith("=", pos + 1)
                operand = not operand
            elif match := IDENTIFIER.match(source, pos):
                word = match[0]
                pos = match.end()
                operand = previous != "." and (
                    word in OPERAND_AFTER
                    or word == "of"
                    and parens
                    and parens[-1] == "for"
                    and not operand
                )
                previous = "" if previous == "." else word
                continue
            elif match := NUMBER.match(source, pos):
                pos = match.end()
                operand = False
            elif char == "(":
                parens.append(previous)
                pos += 1
                operand = True
            elif char == ")":
                if not parens:
                    raise ValueError("unbalanced parenthesis")
                operand = parens.pop() in CONTROL
                pos += 1
            elif char == "{":
                braces += 1
                pos += 1
                operand = True
            elif char == "}":
                pos += 1
                if nested and braces == 0:
                    if parens:
                        raise ValueError("unbalanced interpolation")
                    return pos
                braces -= 1
                if braces < 0:
                    raise ValueError("unbalanced brace")
                operand = None
            elif source[pos : pos + 2] in ("++", "--"):
                pos += 2
            else:
                pos += 1
                operand = char not in "]."
            previous = char
        if nested or braces or parens:
            raise ValueError("unterminated expression")
        return pos

    expression(0)


TAG = re.compile(r"<(/?)([a-zA-Z][^\s/>]*)(?=[\s/>])")
TAG_PART = re.compile(r"""(?:[^>"']++|"[^"]*"|'[^']*')*>""")
RAW = {"script", "style", "textarea", "title", "xmp", "iframe", "noembed", "noframes"}


class Attributes(HTMLParser):
    def handle_starttag(self, tag, attrs):
        self.attrs = dict(attrs)


def html(edits):
    source = edits.source
    pos = 0
    pre = False
    while pos < len(source):
        if source.startswith("<!--", pos):
            end = until(source, pos + 4, "-->")
            pos = edits.cut(pos, end)
        elif tag := TAG.match(source, pos):
            tag_end = TAG_PART.match(source, tag.end())
            if not tag_end:
                raise ValueError("unterminated tag")
            end = tag_end.end()
            name = tag[2].lower()
            if name == "pre":
                pre = not tag[1]
            attrs = Attributes()
            if name in {"script", "style"} and not tag[1]:
                attrs.feed(source[pos:end])
            pos = edits.keep(pos, end)
            if tag[1] or name not in RAW:
                continue
            closing = re.compile(r"</" + name + r"(?=[\s/>])", re.IGNORECASE).search(
                source, pos
            )
            if not closing:
                raise ValueError("unterminated raw text")
            end = closing.start()
            if name in {"script", "style"}:
                mime = (attrs.attrs.get("type") or "").split(";")[0].strip().lower()
                if name == "script" and (
                    mime in {"", "module"}
                    or re.fullmatch(r"(?:text|application)/(?:java|ecma)script", mime)
                ):
                    embedded = Edits(source[pos:end])
                    javascript(embedded)
                elif name == "style" and mime in {"", "text/css"}:
                    embedded = Edits(source[pos:end])
                    css_source(embedded)
                else:
                    pos = edits.keep(pos, end)
                    continue
                for a, b, kind, value in embedded.spans:
                    edits.spans.append((pos + a, pos + b, kind, value))
                pos = end
            else:
                pos = edits.keep(pos, end)
        else:
            end = source.find("<", pos + 1)
            end = len(source) if end < 0 else end
            if pre:
                edits.keep(pos, end)
            pos = end


def css_source(edits):
    source = edits.source
    pos = 0
    while pos < len(source):
        if source[pos] in "\"'":
            pos = edits.keep(pos, quoted(source, pos, source[pos], multiline=False))
        elif source.startswith("/*", pos):
            end = until(source, pos + 2, "*/")
            separates = (
                pos > 0
                and end < len(source)
                and re.match(r"[\w%-]", source[pos - 1])
                and re.match(r"[\w-]", source[end])
            )
            pos = edits.cut(pos, end, " " if separates else "")
        elif source[pos] == "\\":
            pos += 2
        elif source[pos : pos + 4].lower() == "url(" and (
            pos == 0 or not re.match(r"[\w-]", source[pos - 1])
        ):
            start = pos
            pos += 4
            while pos < len(source) and source[pos] != ")":
                if source[pos] in "\"'":
                    pos = quoted(source, pos, source[pos], multiline=False)
                elif source[pos] == "\\":
                    pos += 2
                else:
                    pos += 1
            if pos == len(source):
                raise ValueError("unterminated url")
            pos = edits.keep(start, pos + 1)
        else:
            pos += 1
