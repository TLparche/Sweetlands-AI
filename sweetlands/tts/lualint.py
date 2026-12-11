import argparse
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Issue:
    line: int
    level: str
    message: str


@dataclass(frozen=True)
class Token:
    text: str
    line: int
    kind: str


_LEX = re.compile(
    r"(?P<space>\s+)|(?P<comment>--)|(?P<long>\[(?P<eq>=*)\[)"
    r"""|(?P<string>"(?:\\(?:z\s*|\r?\n|.)|[^"\\\r\n])*"|'(?:\\(?:z\s*|\r?\n|.)|[^'\\\r\n])*')"""
    r"|(?P<name>[a-zA-Z_]\w*)"
    r"|(?P<number>0[xX][0-9a-fA-F]+(?:\.[0-9a-fA-F]*)?(?:[pP][+-]?\d+)?"
    r"|(?:\d+(?:\.(?!\.)\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
    r"|(?P<op>\.\.\.|\.\.|::|//|<<|>>|!=|~=|<=|>=|==|.)",
    re.ASCII,
)
_LONG = re.compile(r"\[(=*)\[")
_FORBIDDEN = {"goto", "::", "//", "&", "|", "~", "<<", ">>", "!=", "require"}
_API = {
    ("string", "pack"),
    ("string", "unpack"),
    ("math", "tointeger"),
    ("table", "move"),
}
_BINARY = {
    "+",
    "-",
    "/",
    "*",
    "^",
    "%",
    "..",
    "<",
    "<=",
    ">",
    ">=",
    "==",
    "~=",
    "and",
    "or",
    "//",
    "&",
    "|",
    "~",
    "<<",
    ">>",
    "!=",
}
_FORMAT = re.compile(r"%(%|[-+ #0]*\d*(?:\.\d+)?[a-zA-Z])")


def _tokens(source, issues):
    tokens = []
    pos, line = 0, 1
    while pos < len(source):
        match = _LEX.match(source, pos)
        end = match.end()
        kind = match.lastgroup
        if kind == "comment":
            bracket = _LONG.match(source, end)
            if not bracket:
                end = source.find("\n", end)
                if end == -1:
                    end = len(source)
            else:
                end = _long_end(source, bracket.end(), bracket[1], line, issues)
        elif kind == "long":
            end = _long_end(source, end, match["eq"], line, issues)
            kind = "string"
        if kind not in {"space", "comment"}:
            tokens.append(Token(source[pos:end], line, kind))
        line += source.count("\n", pos, end)
        pos = end
    tokens.append(Token("", line, "eof"))
    return tokens


def _long_end(source, start, equals, line, issues):
    close = "]" + equals + "]"
    end = source.find(close, start)
    if end == -1:
        issues.append(Issue(line, "error", "unterminated long bracket"))
        return len(source)
    return end + len(close)


def _string_value(token):
    raw = token.text
    if raw.startswith("["):
        bracket = _LONG.match(raw)
        return raw[bracket.end() : -bracket.end()]
    return raw[1:-1]


class _Parser:
    def __init__(self, tokens, issues):
        self.tokens = tokens
        self.issues = issues
        self.i = 0
        self.scopes = [{}]

    @property
    def cur(self):
        return self.tokens[self.i].text

    def pop(self):
        token = self.tokens[self.i]
        if token.kind == "eof":
            raise ValueError("unexpected end of file")
        self.i += 1
        return token

    def eat(self, value):
        if self.cur != value:
            return False
        self.pop()
        return True

    def need(self, value):
        if not self.eat(value):
            raise ValueError(f"expected {value}")

    def name(self):
        if self.tokens[self.i].kind != "name":
            raise ValueError("expected name")
        return self.pop().text

    def names(self):
        names = [self.name()]
        while self.eat(","):
            names.append(self.name())
        return names

    def lookup(self, name):
        return next((s[name] for s in reversed(self.scopes) if name in s), None)

    def expression(self):
        self.atom()
        while self.cur in _BINARY:
            self.pop()
            self.atom()

    def expressions(self):
        spans = []
        while True:
            start = self.i
            self.expression()
            spans.append(self.tokens[start : self.i])
            if not self.eat(","):
                return spans

    def atom(self):
        if self.cur in {"not", "-", "#", "~"}:
            self.pop()
            self.atom()
            return
        if self.eat("function"):
            self.function_body(False)
            return
        if self.eat("{"):
            self.table()
            return
        self.prefix()

    def prefix(self):
        start = self.i
        if self.eat("("):
            self.expression()
            self.need(")")
        else:
            self.pop()
        while True:
            if self.eat(".") or self.eat(":"):
                self.name()
            elif self.eat("["):
                self.expression()
                self.need("]")
            elif self.eat("("):
                opening = self.i - 1
                args = [] if self.cur == ")" else self.expressions()
                self.need(")")
                self.check_call(start, opening, args)
            elif self.eat("{"):
                self.table()
            elif self.tokens[self.i].kind == "string":
                self.pop()
            else:
                return

    def table(self):
        while self.cur != "}":
            if self.eat("["):
                self.expression()
                self.need("]")
                self.need("=")
            elif (
                self.tokens[self.i].kind == "name"
                and self.tokens[self.i + 1].text == "="
            ):
                self.pop()
                self.pop()
            self.expression()
            if not (self.eat(",") or self.eat(";")):
                break
        self.need("}")

    def check_call(self, start, opening, args):
        if not args:
            return
        parts = [item.text for item in self.tokens[max(start, opening - 3) : opening]]
        if parts == ["string", ".", "format"] and args[0][0].kind == "string":
            fmt = _string_value(args[0][0])
            codes = (m[1] for m in _FORMAT.finditer(fmt) if m[1] != "%")
            for code, arg in zip(codes, args[1:]):
                if code.endswith("d") and not self.floored(arg):
                    self.issues.append(
                        Issue(arg[0].line, "warning", "%d expects math.floor")
                    )
        if len(args) > 1 and parts[-2:] in ([".", "call"], [":", "call"]):
            arg = args[1]
            for i, token in enumerate(arg):
                following = arg[i + 1].text if i + 1 < len(arg) else ""
                suspect = token.text in {
                    "self",
                    "obj",
                    "object",
                    "Global",
                }
                if token.text in {"function", "getObjectFromGUID"} or (
                    (suspect or self.lookup(token.text) in {"function", "object"})
                    and following not in {".", ":", "=", "("}
                ):
                    self.issues.append(
                        Issue(
                            token.line, "warning", "call may pass a function or object"
                        )
                    )
                    break

    @staticmethod
    def floored(arg):
        words = [t.text for t in arg]
        if words[:4] != ["math", ".", "floor", "("] or words[-1] != ")":
            return False
        depth = 0
        for i, word in enumerate(words[3:], 3):
            depth += (word == "(") - (word == ")")
            if depth == 0:
                return i == len(words) - 1
        return False

    def assignment(self, target):
        name = target[0].text
        if len(target) == 1:
            if self.lookup(name) is not None:
                return
        elif (
            name in {"_G", "_ENV"} and len(target) == 3 and target[1].text in {".", ":"}
        ):
            name = target[2].text
        elif (
            name in {"_G", "_ENV"}
            and len(target) == 4
            and target[1].text == "["
            and target[2].kind == "string"
        ):
            name = _string_value(target[2])
        else:
            return
        if name != "SL" and not name.startswith(("SL_", "sl_")):
            self.issues.append(
                Issue(target[0].line, "error", f"global assignment to {name}")
            )

    def function_body(self, method):
        self.need("(")
        scope = {"self": "value"} if method else {}
        while self.cur != ")":
            if not self.eat("..."):
                scope[self.name()] = "value"
            if not self.eat(","):
                break
        self.need(")")
        self.block(scope)
        self.need("end")

    def block(self, scope=None):
        self.scopes.append(scope if scope is not None else {})
        self.statements()
        self.scopes.pop()

    def statements(self):
        while self.cur not in {"", "end", "else", "elseif", "until"}:
            self.statement()

    def statement(self):
        if self.eat(";") or self.eat("break"):
            return
        if self.eat("return"):
            if self.cur not in {"", ";", "end", "else", "elseif", "until"}:
                self.expressions()
        elif self.eat("local"):
            scope = self.scopes[-1]
            if self.eat("function"):
                scope[self.name()] = "function"
                self.function_body(False)
            else:
                names = self.names()
                values = self.expressions() if self.eat("=") else []
                for i, name in enumerate(names):
                    first = values[i][0].text if i < len(values) else ""
                    scope[name] = {
                        "function": "function",
                        "getObjectFromGUID": "object",
                    }.get(first, "value")
        elif self.eat("function"):
            start = self.i
            self.name()
            while self.eat("."):
                self.name()
            method = self.eat(":")
            if method:
                self.name()
            self.assignment(self.tokens[start : self.i])
            self.function_body(method)
        elif self.eat("if"):
            self.expression()
            self.need("then")
            self.block()
            while self.eat("elseif"):
                self.expression()
                self.need("then")
                self.block()
            if self.eat("else"):
                self.block()
            self.need("end")
        elif self.eat("for"):
            names = self.names()
            if not self.eat("="):
                self.need("in")
            self.expressions()
            self.need("do")
            self.block(dict.fromkeys(names, "value"))
            self.need("end")
        elif self.eat("while"):
            self.expression()
            self.need("do")
            self.block()
            self.need("end")
        elif self.eat("do"):
            self.block()
            self.need("end")
        elif self.eat("repeat"):
            self.scopes.append({})
            self.statements()
            self.need("until")
            self.expression()
            self.scopes.pop()
        elif self.eat("goto"):
            self.name()
        elif self.eat("::"):
            self.name()
            self.need("::")
        else:
            targets = []
            while True:
                start = self.i
                self.prefix()
                targets.append(self.tokens[start : self.i])
                if not self.eat(","):
                    break
            if self.eat("="):
                for target in targets:
                    self.assignment(target)
                self.expressions()


def lint_source(source: str) -> list[Issue]:
    issues = []
    tokens = _tokens(source, issues)
    for i, token in enumerate(tokens):
        if token.text in _FORBIDDEN:
            issues.append(Issue(token.line, "error", f"unsupported {token.text}"))
        if i + 2 < len(tokens) and tokens[i + 1].text == ".":
            pair = (token.text, tokens[i + 2].text)
            if token.text == "utf8" or pair in _API:
                issues.append(
                    Issue(token.line, "error", f"unsupported {'.'.join(pair)}")
                )
    parser = _Parser(tokens, issues)
    try:
        parser.statements()
        if parser.cur:
            raise ValueError(f"unexpected {parser.cur}")
    except ValueError as exc:
        issues.append(Issue(tokens[parser.i].line, "error", str(exc)))
    return issues


def main(argv=None):
    cli = argparse.ArgumentParser()
    cli.add_argument("files", nargs="+", type=Path)
    errors = 0
    for path in cli.parse_args(argv).files:
        for issue in lint_source(path.read_text(encoding="utf-8")):
            print(f"{path}:{issue.line}: {issue.level}: {issue.message}")
            errors += issue.level == "error"
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
