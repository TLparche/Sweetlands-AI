import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .models import Ruleset
from .stage import build_stage
from .storage import format_ruleset, load_ruleset, ruleset_hash
from .validation import validate


def run_stage(args):
    from sweetlands import paths

    root = args.root or paths.private_dir()
    batches = args.batch
    if not batches and args.root is None:
        batches = paths.private_config().get("stage", {}).get("batches", [])
    if not batches:
        raise ValueError("no proposal batches; pass --batch")
    info = build_stage(root, batches, args.out)
    report = info["report"]
    if args.json:
        print(json.dumps(info))
    else:
        print("applied", len(report["applied"]))
        print("kept", len(report["kept"]))
        print("conflicts", len(report["conflicts"]))
        print("unknown", len(report["unknown"]))
        print("ruleset_hash", info["ruleset_hash"])
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sl-data")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("schema")
    for name in ("validate", "fmt", "hash"):
        command = commands.add_parser(name)
        command.add_argument("dir", type=Path)
        if name == "validate":
            command.add_argument("--allow-draft", action="store_true")
            command.add_argument("--json", action="store_true")
    stage = commands.add_parser("stage")
    stage.add_argument("--root", type=Path)
    stage.add_argument("--batch", action="append", default=[])
    stage.add_argument("--out", type=Path)
    stage.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "stage":
            return run_stage(args)
        if args.command == "schema":
            print(json.dumps(Ruleset.model_json_schema(), indent=2))
        elif args.command == "hash":
            print(ruleset_hash(load_ruleset(args.dir)))
        elif args.command == "fmt":
            format_ruleset(args.dir)
        else:
            result = validate(args.dir, allow_draft=args.allow_draft)
            if args.json:
                print(json.dumps(result))
            else:
                for key in ("review", "manual", "ruleset_hash"):
                    print(key, result[key])
                for card, icons in result["inventory_icon_corrections"].items():
                    print(
                        "inventory_icon_correction",
                        card,
                        icons["inventory"],
                        "->",
                        icons["printed"],
                    )
                for key in ("warnings", "errors"):
                    for message in result[key]:
                        print(message, file=sys.stderr)
            return int(not result["valid"])
    except (ValueError, TypeError, OSError, RuntimeError) as exc:
        if isinstance(exc, ValidationError):
            errors = [
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()
            ]
        else:
            errors = [str(exc)]
        if getattr(args, "json", False):
            print(json.dumps({"valid": False, "errors": errors, "warnings": []}))
        else:
            print("\n".join(errors), file=sys.stderr)
        return 1
    return 0
