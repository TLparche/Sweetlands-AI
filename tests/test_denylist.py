from pathlib import Path

import pytest

from sweetlands.denylist import Denylist, digest


@pytest.mark.parametrize(
    "suffix",
    [
        "이",
        "가",
        "을",
        "를",
        "은",
        "는",
        "의",
        "에",
        "와",
        "과",
        "도",
        "만",
        "로",
        "으로",
        "에서",
        "에게",
        "한테",
        "까지",
        "부터",
        "처럼",
        "보다",
        "이나",
        "나",
        "랑",
        "이랑",
        "이다",
        "입니다",
        "이고",
    ],
)
def test_korean_endings(suffix):
    terms = ["가나다라", "표본 별무늬"]
    deny = Denylist([digest(term) for term in terms], [1, 2])
    assert list(deny.matches("가나다라" + suffix + "\n표본\n별무늬" + suffix)) == [
        (1, digest(terms[0])),
        (2, digest(terms[1])),
    ]


def test_suffix_keeps_original_and_requires_two_syllables(tmp_path):
    terms = tmp_path / "terms"
    terms.write_text("솔바람\n솔바람이\n!빛\n!별빛\n", encoding="utf-8")
    deny = Denylist.build(terms, tmp_path / "hashes")
    assert set(deny.matches("솔바람이")) == {
        (1, digest("솔바람")),
        (1, digest("솔바람이")),
    }
    assert list(deny.matches("별빛으로")) == [(1, digest("별빛"))]
    assert not list(deny.matches("빛으로 빛은 빛입니다"))
    assert list(deny.matches("빛")) == [(1, digest("빛"))]


def test_reveal_only_on_scan_stderr(repo):
    name = "sample.txt"
    term = "Velvet Quasar"
    repo.write(name, "velvet_Quasar")
    repo.git("add", name)
    scan = repo.run("sl-hygiene", "scan", "--staged", "--json", check=False)
    reveal = repo.run("sl-hygiene", "scan", "--reveal", "--json", check=False)
    assert scan.returncode == reveal.returncode == 1
    assert scan.stdout == reveal.stdout
    assert digest("velvet quasar") in reveal.stdout
    assert term not in reveal.stdout + scan.stderr
    assert term in reveal.stderr
    assert "Qz" not in reveal.stderr

    message = repo.write("message", "feat: update sample\n\n" + term)
    empty = repo.git("mktree", data="").stdout.strip()
    tip = repo.git("commit-tree", empty, "-m", "feat: add " + term).stdout.strip()
    proposed = f"refs/heads/master {tip} refs/heads/master {'0' * len(tip)}\n"
    for result in [
        repo.git("hook", "run", "pre-commit", check=False),
        repo.git("hook", "run", "commit-msg", "--", message, check=False),
        repo.cli("pre-push", data=proposed, check=False),
    ]:
        assert result.returncode == 1
        assert digest("velvet quasar") in result.stdout + result.stderr
        assert term not in result.stdout + result.stderr

    terms = Path(repo.env["SWEETLANDS_PRIVATE_DIR"]) / "denylist" / "terms.txt"
    terms.unlink()
    missing = repo.run("sl-hygiene", "scan", "--reveal", check=False)
    assert missing.returncode == 1
    assert "warning" in missing.stderr
