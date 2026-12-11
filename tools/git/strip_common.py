class Edits:
    def __init__(self, source):
        self.source = source
        self.spans = []

    def keep(self, start, end):
        self.spans.append((start, end, "literal", self.source[start:end]))
        return end

    def cut(self, start, end, replacement=""):
        self.spans.append((start, end, "cut", replacement))
        return end

    def render(self):
        output = []
        line = []
        removed = False
        empty = 0

        def flush(newline):
            nonlocal removed, empty
            while line and line[-1][0] != "literal":
                kind, part = line.pop()
                if part.rstrip(" \t"):
                    line.append((kind, part.rstrip(" \t")))
                    break
            value = "".join(part for _, part in line)
            preserved = any(kind == "literal" for kind, _ in line)
            if value or preserved or (not removed and empty < 2):
                output.append(value + newline)
                empty = 0 if value or preserved else empty + 1
            removed = False
            line.clear()

        def emit(kind, value):
            nonlocal removed
            for index, part in enumerate(value.split("\n")):
                if index:
                    flush("\n")
                removed |= kind == "cut"
                if part or kind == "literal":
                    line.append((kind, part))

        pos = 0
        for start, end, kind, value in sorted(self.spans):
            if start < pos:
                raise ValueError("overlapping syntax")
            if start > pos:
                emit("text", self.source[pos:start])
            emit(kind, value)
            pos = end
        if pos < len(self.source):
            emit("text", self.source[pos:])
        flush("")
        return "".join(output)


def line_end(source, pos):
    end = source.find("\n", pos)
    return len(source) if end < 0 else end


def until(source, start, delimiter):
    end = source.find(delimiter, start)
    if end < 0:
        raise ValueError("unterminated delimiter")
    return end + len(delimiter)


def quoted(
    source, start, delimiter, *, escapes=True, doubled=False, multiline=True, lua=False
):
    pos = start + len(delimiter)
    while pos < len(source):
        char = source[pos]
        if escapes and char == "\\":
            pos += 2
            if lua and source[pos - 1 : pos] == "z":
                while pos < len(source) and source[pos].isspace():
                    pos += 1
        elif source.startswith(delimiter, pos):
            pos += len(delimiter)
            if doubled and source.startswith(delimiter, pos):
                pos += len(delimiter)
                continue
            return pos
        elif char == "\n" and not multiline:
            break
        else:
            pos += 1

    raise ValueError("unterminated string")


def block_cut(edits, start, end, space=True):
    source = edits.source
    newlines = source.count("\n", start, end)
    join = (
        not newlines
        and space
        and start
        and end < len(source)
        and not source[start - 1].isspace()
        and not source[end].isspace()
    )
    return edits.cut(start, end, "\n" * newlines or (" " if join else ""))
