import os
import subprocess
import tomllib
from functools import cache
from pathlib import Path


class PrivateDataMissing(RuntimeError):
    pass


def _git_config(key):
    try:
        result = subprocess.run(
            ["git", "config", "--get", key],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def private_dir():
    value = os.environ.get("SWEETLANDS_PRIVATE_DIR") or _git_config(
        "sweetlands.privateDir"
    )
    if not value:
        raise PrivateDataMissing("private data directory is not configured")
    path = Path(value)
    if not path.is_dir():
        raise PrivateDataMissing("private data directory does not exist")
    return path


def has_private_data():
    try:
        private_dir()
    except PrivateDataMissing:
        return False
    return True


@cache
def _load_config(root):
    path = Path(root) / "config.toml"
    if not path.is_file():
        raise PrivateDataMissing("private config.toml is missing")
    with path.open("rb") as stream:
        return tomllib.load(stream)


def private_config():
    return _load_config(str(private_dir()))


def private_path(key):
    root = private_dir()
    paths = private_config().get("paths", {})
    if key not in paths:
        raise PrivateDataMissing(f"private path key is missing: {key}")
    path = Path(paths[key])
    return path if path.is_absolute() else root / path
