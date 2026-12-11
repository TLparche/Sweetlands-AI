import argparse
import shlex
import subprocess
from pathlib import Path


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=root)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    repo = args.repo.resolve()
    config = (
        Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        / "config"
    )
    author = git(repo, "config", "--get", "user.name")
    if not author:
        parser.error("user.name is required")
    driver = shlex.quote((root / "tools/git/strip_comments.py").as_posix())
    settings = {
        "core.hooksPath": (root / "tools/git/hooks").as_posix(),
        "filter.slstrip.clean": f"uv run --no-project python {driver} %f",
        "filter.slstrip.required": "true",
        "sweetlands.expectedAuthor": author,
    }
    for key, value in settings.items():
        if args.dry_run:
            print(f"{key}={value}")
        else:
            git(repo, "config", "--file", str(config), key, value)


if __name__ == "__main__":
    main()
