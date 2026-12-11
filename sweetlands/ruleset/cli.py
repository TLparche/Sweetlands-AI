import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .models import Ruleset
from .storage import format_ruleset, load_ruleset, ruleset_hash
from .validation import validate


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
    args = parser.parse_args(argv)
    try:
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
                for key in ("warnings", "errors"):
                    for message in result[key]:
                        print(message, file=sys.stderr)
            return int(not result["valid"])
    except (ValueError, TypeError, OSError) as exc:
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
