import pytest

CASES = {
    "py": (
        (
            '# omit\n"module docs"\nclass X:\n    ("class docs")\n    async def f(self): "docs"\n'
            'def only():\n    """omit\n    docs"""\nvalue = "#"  # omit\n'
        ),
        'class X:\n    async def f(self): pass\ndef only():\n    pass\nvalue = "#"\n',
    ),
    "lua": (
        (
            "-- omit\nlocal x = '--' -- omit\nlocal y = [==[--\n\n\n\n ]==]\n"
            "local z = a--[=[omit]=]and b\n--[==[omit\n omit]==]\n"
        ),
        "local x = '--'\nlocal y = [==[--\n\n\n\n ]==]\nlocal z = a and b\n",
    ),
    "toml": (
        '# omit\nv = \'# inside\' # omit\nw = """# raw  \n\n\n\nend"""\n',
        'v = \'# inside\'\nw = """# raw  \n\n\n\nend"""\n',
    ),
    "yaml": (
        (
            "# omit\n- key: |2- # omit\n    # raw  \n\n\n\n    tail\n  next: '# literal' # omit\n"
            "plain: doesn't#fragment # omit\nquoted: {k: \"#\", v: 'a''#b'} # omit\n"
        ),
        (
            "- key: |2-\n    # raw  \n\n\n\n    tail\n  next: '# literal'\n"
            "plain: doesn't#fragment\nquoted: {k: \"#\", v: 'a''#b'}\n"
        ),
    ),
    "yml": ("> # omit\n  # kept\n", ">\n  # kept\n"),
    "css": (
        '/* omit */\n.x/* omit */.y {content: "/*"; background: url(a/*b);}\n',
        '.x.y {content: "/*"; background: url(a/*b);}\n',
    ),
    "js": (
        (
            '// omit\nconst s = "//"; /* omit */\nconst t = `/* ${`// ${x /* omit */}`}`;\n'
            "if (ok) /[/*]/.test(s); // omit\nlet n = (a / b) / c;\n"
        ),
        (
            'const s = "//";\nconst t = `/* ${`// ${x }`}`;\n'
            "if (ok) /[/*]/.test(s);\nlet n = (a / b) / c;\n"
        ),
    ),
    "mjs": ("export default /[/]/; // omit\n", "export default /[/]/;\n"),
    "cjs": ("module.exports = /[/*]/; // omit\n", "module.exports = /[/*]/;\n"),
    "html": (
        (
            '<!-- omit -->\n<textarea><!-- raw --></textarea>\n<p title="<!--x-->">x<!-- omit -->y</p>\n'
            '<script type="module">const x = "//"; // omit\n</script><style>b {content:"/*"}/* omit */</style>\n'
        ),
        (
            '<textarea><!-- raw --></textarea>\n<p title="<!--x-->">xy</p>\n'
            '<script type="module">const x = "//";\n</script><style>b {content:"/*"}</style>\n'
        ),
    ),
}


@pytest.mark.parametrize("ext", CASES)
def test_index_and_worktree(repo, ext):
    original, expected = CASES[ext]
    name = "test file's." + ext
    file = repo.write(name, original)
    repo.git("add", "--", name)
    indexed = repo.git("show", ":" + name).stdout
    assert indexed == expected
    assert file.read_bytes() == original.encode()
    if ext == "py":
        compile(indexed, name, "exec")
    driver = repo.tools / "strip_comments.py"
    assert (
        repo.run(
            "uv", "run", "--no-project", "python", driver, name, data=indexed
        ).stdout
        == indexed
    )


def test_python_directives(repo):
    directives = (
        "#!/usr/bin/env python\n# -*- coding: utf-8 -*-\n# /// script\n"
        '# requires-python = ">=3.12"\n# ///\n# fmt: off\n'
        "x = 0  # type: int\nv = x  # noqa: F841\n# pragma: no cover\n"
    )
    repo.write("a.py", directives + "# omit\n\n\n\n\nv = 1    \n")
    repo.git("add", "a.py")
    assert repo.git("show", ":a.py").stdout == directives + "\n\nv = 1\n"


def test_invalid_source_is_never_staged(repo):
    repo.write("bad.py", "if (\n")
    assert repo.git("add", "bad.py", check=False).returncode != 0
    assert not repo.git("ls-files", "bad.py").stdout


def test_checkout_of_filtered_files(repo, tmp_path):
    repo.write("mod.py", "x = 1  # note\n")
    repo.git("add", "mod.py", ".gitattributes")
    repo.git("commit", "-q", "-m", "feat: add module\n\n모듈 추가")
    other = tmp_path / "second worktree"
    repo.git("worktree", "add", "-q", "--detach", str(other), "HEAD")
    assert (other / "mod.py").read_bytes() == b"x = 1\n"
    (repo.path / "mod.py").unlink()
    repo.git("checkout", "--", "mod.py")
    assert (repo.path / "mod.py").read_bytes() == b"x = 1\n"
