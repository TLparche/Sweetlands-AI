import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

from sweetlands.denylist import Denylist, digest, term_entries

LIMIT = 1_000_000
DIRECTORIES = {
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".cache",
    "dist",
    "build",
    "gamefile",
    "private-data",
    "runs",
    "logs",
    ".codex",
    ".claude",
    ".git",
}
EXTENSIONS = {
    ".md",
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".bmp",
    ".svg",
    ".tif",
    ".tiff",
    ".ico",
    ".pt",
    ".pth",
    ".ckpt",
    ".safetensors",
    ".onnx",
    ".log",
    ".pyc",
    ".pyo",
    ".pyd",
}
HOST = re.compile("steam" + "usercontent", re.IGNORECASE)
PROFILE = re.compile(
    r"(?:[a-z]:[/\\]+users[/\\]+|/(?:[a-z]/users|home|users)/)[^\s/\\'\"<>]+",
    re.IGNORECASE,
)
PRIVATE = re.compile(
    r"(?:[a-z]:[/\\]+|(?<![\w.])[/\\]+)(?:[^\r\n\"'<>|/\\]+[/\\]+)*private-data(?=[/\\\s\"'<>]|$)",
    re.IGNORECASE,
)
EMAIL = re.compile(r"[\w.+%-]+@(?:[\w-]+\.)+[a-z]{2,}\b", re.IGNORECASE)
GITHUB_NOREPLY = re.compile(
    r"[^@\s<>]+@users\.noreply\.github\.com", re.IGNORECASE | re.ASCII
)
SIGNATURE = re.compile(
    r"co-authored-by|generated with|signed-off-by|claude|anthropic|codex|openai|chatgpt|copilot",
    re.IGNORECASE,
)
TITLE = re.compile(
    r"(feat|fix|refactor|perf|test|chore|build|ci|style|revert|docs): [a-z0-9].{0,49}"
)
MASTER = "refs/heads/master"
SAVE_KEYS = {"objectstates", "luascript", "luascriptstate"}
JSON_STRING = re.compile(r'"(?:[^"\\]++|\\.)*"')


class ConfigError(Exception):
    pass


def git(*args, optional=False, repo=None, data=None):
    command = ["git", "--no-replace-objects"]
    if repo is not None:
        command.extend(["-C", repo])
    command.extend(args)
    result = subprocess.run(
        command,
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode == 1 and optional:
        return b""
    if result.returncode:
        raise ConfigError("git query failed")
    return result.stdout


def config(key, *, boolean=False, repo=None, default=""):
    mode = ("--bool",) if boolean else ()
    raw = git("config", *mode, "--get", key, optional=True, repo=repo)
    return raw.decode().removesuffix("\n") if raw else default


def list_file(repo=None):
    private = os.environ.get("SWEETLANDS_PRIVATE_DIR") or config(
        "sweetlands.privateDir", repo=repo
    )
    return (
        Path(repo or ".", private) / "denylist" / "denylist.sha256" if private else None
    )


def effective_identity(role):
    value = git("var", f"GIT_{role}_IDENT").decode()
    name, rest = value.rsplit(" <", 1)
    return name, rest.split(">", 1)[0]


def cleaned_message(value):
    marker = config("core.commentChar") or "#"
    scissors = " ------------------------ >8 ------------------------"
    lines = []
    for line in value.split("\n"):
        if marker == "auto" and line[1:] == scissors and line[0] in "#;@!$%^&|:":
            marker = line[0]
        if line == marker + scissors:
            break
        lines.append(line)
    return git(
        "-c",
        f"core.commentChar={marker}",
        "stripspace",
        "--strip-comments",
        data="\n".join(lines).encode(),
    ).decode()


def load_list():
    path = list_file()
    if path and path.is_file():
        try:
            return Denylist.read(path)
        except (ValueError, OSError) as exc:
            raise ConfigError("invalid denylist") from exc
    if config("sweetlands.requireDenylist", boolean=True) == "true":
        raise ConfigError("required denylist is missing")
    print("warning: denylist unavailable", file=sys.stderr)
    return Denylist()


def reveal_terms(scanner):
    wanted = scanner.deny.hashes.intersection(issue.hash for issue in scanner.issues)
    if not wanted:
        return
    terms = list_file().with_name("terms.txt")
    try:
        found = {(key, term) for term, _, key in term_entries(terms) if key in wanted}
    except (OSError, UnicodeError):
        print("warning: cannot read private terms for reveal", file=sys.stderr)
        return
    for key, term in sorted(found):
        print(f"{key} {json.dumps(term, ensure_ascii=False)}", file=sys.stderr)
    if wanted - {key for key, _ in found}:
        print("warning: some matching hashes have no private term", file=sys.stderr)


def sensitive(value):
    for number, line in enumerate(value.splitlines(), 1):
        for pattern in (HOST, PROFILE, PRIVATE, EMAIL):
            for match in pattern.finditer(line):
                if pattern is EMAIL:
                    local, domain = match[0].lower().split("@")
                    if local in {"noreply", "no-reply"} or "noreply" in domain.split(
                        "."
                    ):
                        continue
                yield number, digest(match[0])


@dataclass(frozen=True)
class Issue:
    path: str
    line: int
    hash: str


class Scanner:
    def __init__(self, deny):
        self.deny = deny
        self.issues = set()
        self.seen = set()

    def matches(self, value):
        yield from sensitive(value)
        yield from self.deny.matches(value)

    def findings(self, label, value):
        for line, key in self.matches(value):
            self.issues.add(Issue(label, line, key))

    def flag(self, label, value, line=0):
        self.issues.add(Issue(label, line, digest(value)))

    def path(self, name):
        matches = list(self.matches(name))
        label = "<path-" + digest(name)[:16] + ">" if matches else name
        for _, key in matches:
            self.issues.add(Issue(label, 0, key))
        path = PurePosixPath(name.lower())
        if (
            path.suffix in EXTENSIONS
            or path.name in EXTENSIONS
            or any(ord(c) < 32 for c in name)
            or any(p in DIRECTORIES or p.endswith(".egg-info") for p in path.parts)
        ):
            self.flag(label, name)
        return label

    def content(self, label, name, data):
        if len(data) > LIMIT:
            self.flag(label, "oversize")
            return
        try:
            value = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            self.flag(label, "non-utf8")
            return
        if "\x00" in value:
            self.flag(label, "binary")
            return
        self.findings(label, value)
        if name.lower().endswith(".json"):
            try:
                json.loads(value)
            except (ValueError, RecursionError):
                self.flag(label, "invalid json")
                return
            line = 1
            previous = 0
            for token in JSON_STRING.finditer(value):
                line += value.count("\n", previous, token.start())
                previous = token.end()
                decoded = json.loads(token[0])
                if decoded.casefold() in SAVE_KEYS and re.compile(r"\s*:").match(
                    value, previous
                ):
                    self.flag(label, "save data", line)
                if "\\" in token[0]:
                    for _, key in self.matches(decoded):
                        self.issues.add(Issue(label, line, key))

    def blob(self, name, mode, oid):
        entry = name, mode, oid
        if entry in self.seen:
            return
        self.seen.add(entry)
        label = self.path(name)
        if mode not in {b"100644", b"100755"}:
            self.flag(label, "unsupported entry")
        elif int(git("cat-file", "-s", oid)) > LIMIT:
            self.flag(label, "oversize")
        else:
            self.content(label, name, git("cat-file", "blob", oid))

    def staged(self):
        fields = git(
            "diff",
            "--cached",
            "--raw",
            "--no-renames",
            "--no-abbrev",
            "--diff-filter=ACMRTUXB",
            "-z",
            "--",
        ).split(b"\0")
        for header, name in zip(fields[0:-1:2], fields[1::2], strict=True):
            _, mode, _, oid, _ = header.split()
            self.blob(os.fsdecode(name), mode, oid.decode())

    def tree(self, ref):
        for item in git("ls-tree", "-rz", "--full-tree", ref).split(b"\0"):
            if item:
                meta, name = item.split(b"\t", 1)
                mode, _, oid = meta.split()
                self.blob(os.fsdecode(name), mode, oid.decode())

    def disk(self, names):
        root = Path(
            os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\n"))
        ).resolve()
        for name in names:
            path = Path(os.path.abspath(name))
            if not path.is_relative_to(root):
                raise ConfigError("path outside repository")
            label = self.path(path.relative_to(root).as_posix())
            if path.resolve() != path or not path.is_file():
                self.flag(label, "unsupported entry")
                continue
            with path.open("rb") as stream:
                self.content(label, name, stream.read(LIMIT + 1))

    def identity(self, identities):
        expected = config("sweetlands.expectedAuthor")
        if not expected:
            raise ConfigError("expected author is missing")
        expected_email = config("sweetlands.expectedEmail", default=None)
        for name, email in identities:
            if name != expected:
                self.flag("<identity>", name)
            valid = (
                email == expected_email
                if expected_email is not None
                else GITHUB_NOREPLY.fullmatch(email)
            )
            if not valid:
                self.flag("<identity>", email)

    def message(self, value, *, initial_root=False):
        lines = value.splitlines()
        title = lines[0] if lines else ""
        if not (
            initial_root
            or TITLE.fullmatch(title)
            or title.startswith(("Merge ", 'Revert "'))
        ):
            self.flag("<message>", title, 1)
        if len(lines) > 1 and lines[1] != "":
            self.flag("<message>", lines[1], 2)
        for i, line in enumerate(lines, 1):
            if SIGNATURE.search(line):
                self.flag("<message>", line, i)
        self.findings("<message>", value)

    def push(self, lines):
        for line in lines:
            local, tip, remote, old = line.split()
            if (
                local != MASTER
                or remote != MASTER
                or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", tip)
                or len(old) != len(tip)
                or not re.fullmatch(r"[0-9a-f]+", old)
                or not tip.strip("0")
            ):
                self.flag("<ref>", line)
                continue
            revision = old + ".." + tip if old.strip("0") else tip
            for oid in git("rev-list", revision, "--").decode().splitlines():
                metadata = git(
                    "show",
                    "-s",
                    "--no-notes",
                    "--format=format:%an%x00%ae%x00%cn%x00%ce%x00%B",
                    oid,
                )
                author, author_email, committer, committer_email, message = (
                    metadata.decode().split("\0", 4)
                )
                self.identity([(author, author_email), (committer, committer_email)])
                initial_root = False
                if message in {"Initial commit", "Initial commit\n"}:
                    header = git("cat-file", "commit", oid).split(b"\n\n", 1)[0]
                    initial_root = not any(
                        field.startswith(b"parent ") for field in header.splitlines()
                    )
                self.message(message, initial_root=initial_root)
                self.tree(oid)


def main(argv=None):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    scan = sub.add_parser("scan")
    group = scan.add_mutually_exclusive_group()
    group.add_argument("--staged", action="store_true")
    group.add_argument("--all", action="store_true")
    group.add_argument("--paths", nargs="+")
    scan.add_argument("--json", action="store_true")
    scan.add_argument("--reveal", action="store_true")
    build = sub.add_parser("build-denylist")
    build.add_argument("--terms", type=Path, required=True)
    sub.add_parser("pre-commit")
    sub.add_parser("commit-msg").add_argument("file", type=Path)
    sub.add_parser("pre-push").add_argument("remote", nargs="*")
    args = parser.parse_args(argv)
    try:
        if args.action == "build-denylist":
            path = list_file()
            if not path:
                raise ConfigError("private directory is missing")
            result = Denylist.build(args.terms, path)
            print(f"{len(result.hashes)} terms")
            return 0
        scanner = Scanner(load_list())
        if args.action == "scan":
            if args.all:
                scanner.tree("HEAD")
            elif args.paths:
                scanner.disk(args.paths)
            else:
                scanner.staged()
            if args.reveal:
                reveal_terms(scanner)
        elif args.action == "pre-commit":
            scanner.identity(
                effective_identity(role) for role in ("AUTHOR", "COMMITTER")
            )
            scanner.staged()
        elif args.action == "commit-msg":
            scanner.message(cleaned_message(args.file.read_text(encoding="utf-8")))
        else:
            scanner.push(sys.stdin)
        issues = sorted(scanner.issues, key=lambda i: (i.path, i.line, i.hash))
        if getattr(args, "json", False):
            print(json.dumps([asdict(i) for i in issues], ensure_ascii=True))
        elif issues:
            for issue in issues:
                print(
                    f"{json.dumps(issue.path, ensure_ascii=True)}:{issue.line} {issue.hash}"
                )
        elif args.action == "scan":
            print("clean")
        return int(bool(issues))
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, ValueError, RecursionError):
        print("cannot read configuration or input", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
