import argparse
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from sweetlands.hygiene import GITHUB_NOREPLY, config, git, list_file


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=root)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    repo = args.repo.resolve()
    config_file = (
        Path(
            git("rev-parse", "--path-format=absolute", "--git-common-dir", repo=repo)
            .decode()
            .strip()
        )
        / "config"
    )
    author = config("user.name", repo=repo)
    if not author:
        parser.error("user.name is required")
    driver = shlex.quote((root / "tools/git/strip_comments.py").as_posix())
    settings = {
        "core.hooksPath": (root / "tools/git/hooks").as_posix(),
        "filter.slstrip.clean": f"uv run --no-project python {driver} %f",
        "filter.slstrip.smudge": "cat",
        "filter.slstrip.required": "true",
        "sweetlands.expectedAuthor": author,
    }
    email = config("user.email", repo=repo)
    if GITHUB_NOREPLY.fullmatch(email):
        settings["sweetlands.expectedEmail"] = email
    else:
        print("warning: set user.email to a GitHub noreply address", file=sys.stderr)
    denylist = list_file(repo)
    if denylist and denylist.is_file():
        settings["sweetlands.requireDenylist"] = "true"
    for key, value in settings.items():
        if args.dry_run:
            print(f"{key}={value}")
        else:
            git("config", "--file", str(config_file), key, value, repo=repo)


if __name__ == "__main__":
    main()
