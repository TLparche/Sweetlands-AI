import json

import pytest

from sweetlands.denylist import Denylist, digest, words


def test_denylist(tmp_path):
    terms = tmp_path / "terms.txt"
    terms.write_text(
        "A_B\nFullWidth\nＶＥＬＶＥＴ\nabcde\n별빛\n별빛결\n!xy\n", encoding="utf-8"
    )
    target = tmp_path / "index"
    Denylist.build(terms, target)
    stored = Denylist.read(target)
    assert words("a-B FULLWidth FooBar 별빛결!") == [
        "a",
        "b",
        "full",
        "width",
        "foo",
        "bar",
        "별빛결",
    ]
    assert stored.hashes == {
        digest(term) for term in ["a b", "full width", "velvet", "별빛결", "xy"]
    }
    assert list(stored.matches("noise\nA\nB")) == [(2, digest("a b"))]
    assert "velvet" not in target.read_text()
    assert words("a中b") == ["a", "b"]


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("notes.md", "text"),
        ("image.PnG", b"image"),
        ("big", b"0" * 1_000_001),
        ("a", "test steam" + "usercontent"),
        ("a", "C:" + "\\Users\\" + "fixture"),
        ("a", "/" + "c/Users" + "/fixture"),
        ("a", "/" + "home" + "/fixture"),
        ("a", "Z:" + "/fixture/" + "private-data" + "/one"),
        ("a", "private.person@" + "example.invalid"),
        ("a", "velvetQuasar"),
        ("runs/empty", ""),
        ("a.json", '{"ObjectStates":[]}'),
    ],
)
def test_precommit_rejects_index(repo, name, data):
    repo.write(name, data)
    repo.git("add", "-f", "--", name)
    repo.write(name, "")
    result = repo.git("hook", "run", "pre-commit", check=False)
    assert result.returncode == 1
    assert "velvetQuasar" not in result.stderr


def test_clean_index_and_scan_modes(repo):
    name = "a.py"
    repo.write(name, "v = 0  # Velvet Quasar\n")
    repo.git("add", name)
    assert json.loads(repo.cli("scan", "--json").stdout) == []
    repo.git("commit", "-m", "feat: add sample", "-m", "예시를 추가합니다.")
    repo.write(name, 'v = "velvet quasar"\n')
    assert repo.cli("scan", "--all").stdout.strip() == "clean"
    disk = repo.cli("scan", "--paths", name, "--json", check=False)
    assert disk.returncode == 1
    assert json.loads(disk.stdout) == [
        {"path": name, "line": 1, "hash": digest("velvet quasar")}
    ]


def test_sensitive_filename_and_missing_list(repo):
    name = "velvet_quasar.txt"
    repo.write(name, "ok")
    result = repo.cli("scan", "--json", "--paths", name, check=False)
    assert result.returncode == 1
    assert name not in result.stdout
    missing = {"SWEETLANDS_PRIVATE_DIR": str(repo.path / "missing")}
    assert repo.cli("scan", env=missing, check=False).returncode == 2
    repo.git("config", "sweetlands.requireDenylist", "false")
    assert "warning" in repo.cli("scan", env=missing).stderr


@pytest.mark.parametrize("role", ["AUTHOR", "COMMITTER"])
def test_effective_identity(repo, role):
    assert (
        repo.git(
            "hook",
            "run",
            "pre-commit",
            env={"GIT_" + role + "_NAME": "Incorrect"},
            check=False,
        ).returncode
        == 1
    )


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("feat: add parser\n\n구문을 분석합니다.\n", 0),
        ("fix: correct count\n\n1. 계산을 고칩니다.\n2. 예시를 추가합니다.\n", 0),
        ("Merge x into master\n", 0),
        ('Revert "feat: add x"\n', 0),
        ("invalid\n", 1),
        ("Initial commit\n", 1),
        ("fix: example\nbody\n", 1),
        ("fix: example\n\nGenerated WITH help\n", 1),
        ("fix: example\n\nCo-Authored-By: helper\n", 1),
        ("fix: example\n\nsigned-off-by: person\n", 1),
        ("fix: example\n\nCoPiLoT\n", 1),
        ("fix: example\n\nVelvet Quasar\n", 1),
    ],
)
def test_commit_msg(repo, message, code):
    file = repo.write("message", message)
    assert (
        repo.git("hook", "run", "commit-msg", "--", file, check=False).returncode
        == code
    )


def test_allowed_json_and_setup_dry_run(repo):
    name = "fixture.json"
    repo.write(name, '{"n":1}')
    assert repo.cli("scan", "--paths", name).returncode == 0
    configuration = repo.path / ".git/config"
    before = configuration.read_bytes()
    output = repo.run(
        "uv",
        "run",
        "--no-project",
        "python",
        repo.tools / "setup_repo.py",
        "--dry-run",
        "--repo",
        repo.path,
    ).stdout
    assert "filter.slstrip.required=true" in output
    assert "filter.slstrip.smudge=cat" in output
    assert "sweetlands.requireDenylist=true" in output
    assert "sweetlands.expectedEmail=fixture@users.noreply.github.com" in output
    assert configuration.read_bytes() == before


def test_setup_email_warning_and_private_path_precedence(repo, tmp_path):
    script = repo.tools / "setup_repo.py"
    repo.git("config", "--unset", "sweetlands.expectedEmail")
    repo.git("config", "--unset", "sweetlands.requireDenylist")
    private = repo.env["SWEETLANDS_PRIVATE_DIR"]
    repo.git("config", "sweetlands.privateDir", private)
    other_email = "fixture@" + "example.invalid"
    repo.git("config", "user.email", other_email)
    args = ("uv", "run", "--no-project", "python", script, "--repo", repo.path)
    different = {"SWEETLANDS_PRIVATE_DIR": str(tmp_path / "empty")}
    dry = repo.run(*args, "--dry-run", env=different)
    assert "warning" in dry.stderr
    assert other_email not in dry.stdout + dry.stderr
    assert "expectedEmail" not in dry.stdout
    assert "requireDenylist" not in dry.stdout
    fallback = {"SWEETLANDS_PRIVATE_DIR": ""}
    assert (
        "sweetlands.requireDenylist=true"
        in repo.run(*args, "--dry-run", env=fallback).stdout
    )
    repo.run(*args, env=fallback)
    assert (
        repo.git("config", "--get", "sweetlands.requireDenylist").stdout.strip()
        == "true"
    )
    assert (
        repo.git("config", "--get", "sweetlands.expectedEmail", check=False).returncode
        == 1
    )


@pytest.mark.parametrize("role", ["AUTHOR", "COMMITTER"])
def test_email_identity(repo, role):
    key = f"GIT_{role}_EMAIL"
    wrong = "person@" + "example.invalid"
    alternate = "alternate@users.noreply.github.com"

    def check(email):
        return repo.git("hook", "run", "pre-commit", env={key: email}, check=False)

    assert check(alternate).returncode == 1
    repo.git("config", "--unset", "sweetlands.expectedEmail")
    assert check(alternate).returncode == 0
    refusal = check(wrong)
    assert refusal.returncode == 1
    assert wrong not in refusal.stdout + refusal.stderr
    assert digest(wrong) in refusal.stdout + refusal.stderr
    repo.git("config", "sweetlands.expectedEmail", wrong)
    repo.git("config", "user.email", wrong)
    assert check(wrong).returncode == 0
    assert check(wrong.upper()).returncode == 1


@pytest.mark.parametrize("marker", ["#", ";"])
def test_editor_message_cleanup(repo, marker):
    if marker != "#":
        repo.git("config", "core.commentChar", marker)
    title = "feat: edit sample\n\n"
    comments = marker + " CoPiLoT Velvet Quasar\n"
    cut = marker + " ------------------------ >8 ------------------------\n"
    diff = "diff --git a/file b/file\n+ Velvet Quasar generated with help\n"
    file = repo.write("message", title + comments + "본문\n\n" + cut + diff)
    repo.git("hook", "run", "commit-msg", "--", file)
    for body in ["signed-off-by: fixture", "Velvet Quasar"]:
        file = repo.write("message", title + comments + body + "\n" + cut + diff)
        assert (
            repo.git("hook", "run", "commit-msg", "--", file, check=False).returncode
            == 1
        )


def test_escaped_json_reports_source_line(repo):
    name = "fixture.json"
    repo.write(name, '{\n  "value": "Velvet\\u0020Quasar"\n}')
    result = repo.cli("scan", "--paths", name, "--json", check=False)
    assert result.returncode == 1
    assert json.loads(result.stdout) == [
        {"path": name, "line": 2, "hash": digest("velvet quasar")}
    ]


def test_push_history_and_refs(repo, tmp_path):
    repo.git("commit", "--allow-empty", "-m", "build: initialize fixture")
    bare = tmp_path / "remote.git"
    repo.git("clone", "--bare", str(repo.path), str(bare))
    repo.git("remote", "add", "origin", str(bare))
    baseline = repo.git("rev-parse", "HEAD").stdout.strip()
    repo.git("commit", "--allow-empty", "-m", "feat: add fixture")
    repo.git("push", "--dry-run", "origin", "master:master")
    assert (
        repo.git("--git-dir", str(bare), "rev-parse", "master").stdout.strip()
        == baseline
    )
    repo.git("branch", "topic")
    repo.git("tag", "sample")
    for refspec in (
        "topic:topic",
        "topic:master",
        "master:refs/orca/x",
        "refs/tags/sample",
        ":master",
    ):
        assert (
            repo.git("push", "--dry-run", "origin", refspec, check=False).returncode
            != 0
        )
    blob = repo.git("hash-object", "-w", "--stdin", data="example\n").stdout.strip()
    tree = repo.git("mktree", "-z", data=f"100644 blob {blob}\told.md\0").stdout.strip()
    bad = repo.git(
        "commit-tree", tree, "-p", "HEAD", "-m", "feat: import history"
    ).stdout.strip()
    clean = repo.git("rev-parse", "HEAD^{tree}").stdout.strip()
    tip = repo.git(
        "commit-tree", clean, "-p", bad, "-m", "fix: clean history"
    ).stdout.strip()
    repo.git("update-ref", "refs/heads/master", tip, "HEAD")
    result = repo.git("push", "--dry-run", "origin", "master:master", check=False)
    assert result.returncode != 0
    assert "old.md" in result.stdout + result.stderr


def test_initial_message_only_exempts_existing_roots(repo, tmp_path):
    tree = repo.git("write-tree").stdout.strip()
    root = repo.git("commit-tree", tree, "-m", "Initial commit").stdout.strip()
    repo.git("update-ref", "refs/heads/master", root)
    repo.git("commit", "--allow-empty", "-m", "feat: add sample")
    bare = tmp_path / "empty.git"
    repo.git("init", "--bare", "-b", "master", str(bare))
    repo.git("push", "--dry-run", str(bare), "master:master")
    assert not repo.git("--git-dir", str(bare), "show-ref", check=False).stdout
    child = repo.git(
        "commit-tree", tree, "-p", "HEAD", "-m", "Initial commit"
    ).stdout.strip()
    repo.git("update-ref", "refs/heads/master", child, "HEAD")
    assert (
        repo.git(
            "push", "--dry-run", str(bare), "master:master", check=False
        ).returncode
        != 0
    )


def test_pushed_metadata_and_tree_still_checked(repo):
    tree = repo.git("write-tree").stdout.strip()

    def push(oid):
        data = f"refs/heads/master {oid} refs/heads/master {'0' * len(oid)}\n"
        return repo.cli("pre-push", data=data, check=False)

    for role in ("AUTHOR", "COMMITTER"):
        bad = "member@" + "example.invalid"
        oid = repo.git(
            "commit-tree", tree, "-m", "Initial commit", env={f"GIT_{role}_EMAIL": bad}
        ).stdout.strip()
        rejected = push(oid)
        assert rejected.returncode == 1
        assert digest(bad) in rejected.stdout
        assert bad not in rejected.stdout + rejected.stderr
    blob = repo.git("hash-object", "-w", "--stdin", data="value").stdout.strip()
    banned = repo.git(
        "mktree", "-z", data=f"100644 blob {blob}\told.md\0"
    ).stdout.strip()
    oid = repo.git("commit-tree", banned, "-m", "Initial commit").stdout.strip()
    assert "old.md" in push(oid).stdout
    for title, body in [
        ("Initial commit", "extra"),
        ("feat: edit sample", "# CoPiLoT"),
        (
            "feat: edit sample",
            "# ------------------------ >8 ------------------------\nVelvet Quasar",
        ),
    ]:
        oid = repo.git("commit-tree", tree, "-m", title, "-m", body).stdout.strip()
        assert push(oid).returncode == 1
