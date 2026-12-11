import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


class Repository:
    def __init__(self, path, tools, private):
        self.path = path
        self.tools = tools
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            SWEETLANDS_PRIVATE_DIR=str(private),
            PYTHONUTF8="1",
        )

    def run(self, *args, data="", check=True, env=None):
        return subprocess.run(
            args,
            cwd=self.path,
            env=self.env | (env or {}),
            input=data,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=check,
        )

    def git(self, *args, **kwargs):
        return self.run("git", *args, **kwargs)

    def cli(self, *args, **kwargs):
        return self.run(
            "uv",
            "run",
            "--no-project",
            "python",
            self.tools / "hygiene.py",
            *args,
            **kwargs,
        )

    def write(self, name, data):
        file = self.path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data if isinstance(data, bytes) else data.encode())
        return file


@pytest.fixture(scope="session")
def installation(tmp_path_factory):
    target = tmp_path_factory.mktemp("installation") / "worker's 도구"
    shutil.copytree(
        ROOT / "tools/git",
        target / "tools/git",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copytree(
        ROOT / "sweetlands",
        target / "sweetlands",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    for file in (target / "tools/git/hooks").iterdir():
        file.chmod(0o755)
    return target / "tools/git"


@pytest.fixture
def repo(tmp_path, installation):
    folder = tmp_path / "working tree"
    folder.mkdir()
    private = tmp_path / "private"
    private.mkdir()
    repository = Repository(folder, installation, private)
    repository.git("init", "-q", "-b", "master")
    repository.git("config", "user.name", "Fixture Person")
    repository.git("config", "user.email", "fixture@users.noreply.github.com")
    terms = private / "denylist" / "terms.txt"
    terms.parent.mkdir()
    terms.write_text("Velvet Quasar\n!Qz\n", encoding="utf-8")
    repository.cli("build-denylist", "--terms", terms)
    repository.run(
        "uv",
        "run",
        "--no-project",
        "python",
        installation / "setup_repo.py",
        "--repo",
        folder,
    )
    shutil.copyfile(ROOT / ".gitattributes", folder / ".gitattributes")
    return repository


def pytest_collection_modifyitems(config, items):
    from sweetlands.paths import has_private_data

    if has_private_data():
        return
    skip = pytest.mark.skip(reason="private data unavailable")
    for item in items:
        if "private" in item.keywords:
            item.add_marker(skip)
