import hashlib
import os
import re
import tempfile
import unicodedata
from collections import deque
from pathlib import Path


def digest(value):
    return hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()


def words(value):
    value = unicodedata.normalize("NFKC", value)
    value = re.sub(r"([A-Z])([A-Z][a-z])", r"\1 \2", value)
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    folded = value.casefold()
    if folded.isascii():
        return re.findall(r"[a-z0-9]+", folded)
    return "".join(
        c
        if c.isdecimal()
        or c.isalpha()
        and (c.isascii() or unicodedata.name(c, "").startswith(("LATIN ", "HANGUL ")))
        else " "
        for c in folded
    ).split()


def eligible(tokens):
    if len(tokens) != 1:
        return bool(tokens)
    term = tokens[0]
    return (
        len(term) >= 6 and all("LATIN" in unicodedata.name(c, "") for c in term)
    ) or re.fullmatch(r"[가-힣]{3,}", term) is not None


class Denylist:
    def __init__(self, hashes=(), lengths=()):
        self.hashes = set(hashes)
        self.lengths = sorted(set(lengths))

    @classmethod
    def read(cls, path):
        header, *rows = path.read_text(encoding="utf-8").splitlines()
        if not header.startswith("# ngrams"):
            raise ValueError("invalid denylist")
        lengths = list(map(int, header.removeprefix("# ngrams").split()))
        if (
            any(n <= 0 for n in lengths)
            or bool(rows) != bool(lengths)
            or any(not re.fullmatch(r"[a-f0-9]{64}", row) for row in rows)
        ):
            raise ValueError("invalid denylist")
        return cls(rows, lengths)

    @classmethod
    def build(cls, terms, target):
        result = cls()
        lengths = set()
        for line in Path(terms).read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            forced = line.startswith("!")
            tokens = words(line[1:] if forced else line)
            if tokens and (forced or eligible(tokens)):
                lengths.add(len(tokens))
                result.hashes.add(digest(" ".join(tokens)))
        result.lengths = sorted(lengths)
        target.parent.mkdir(parents=True, exist_ok=True)
        header = "# ngrams " + " ".join(map(str, result.lengths))
        data = "\n".join([header.rstrip(), *sorted(result.hashes)]) + "\n"
        name = None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as file:
                name = file.name
                file.write(data.encode("ascii"))
            os.replace(name, target)
        finally:
            if name:
                Path(name).unlink(missing_ok=True)
        return result

    def matches(self, value):
        if not self.lengths:
            return
        window = deque(maxlen=self.lengths[-1])
        for line, part in enumerate(value.splitlines(), 1):
            for word in words(part):
                window.append((line, word))
                ending = list(window)
                for size in self.lengths:
                    if size > len(window):
                        break
                    pieces = ending[-size:]
                    key = digest(" ".join(w for _, w in pieces))
                    if key in self.hashes:
                        yield pieces[0][0], key
