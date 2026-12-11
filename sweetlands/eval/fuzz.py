import argparse
import json
from functools import partial
from pathlib import Path

from sweetlands.engine import Game, GameSpec
from sweetlands.ruleset import load_ruleset

from .audit import check_trace, fuzz_game
from .common import TOY, character_factories, check_output, map_games, save_json
from .replay import Replay


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Audit random games or replay a saved trace"
    )
    parser.add_argument("--ruleset", type=Path, default=TOY)
    parser.add_argument(
        "--factory", help="module:builder accepting (ruleset, character_id)"
    )
    parser.add_argument(
        "--games", type=int, default=1, help="total games across characters"
    )
    parser.add_argument("--procs", type=int, default=1)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--max-steps", type=int, default=1024)
    parser.add_argument(
        "--failure-file", type=Path, default=Path(".cache/fuzz-failure.json")
    )
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args(argv)
    if min(args.games, args.procs, args.max_steps) < 1 or args.seed < 0:
        parser.error("expected positive counts and a nonnegative seed")
    digest, factories = character_factories(args.ruleset, args.factory)
    if args.replay:
        document = json.loads(args.replay.read_text(encoding="utf-8"))
        replay = Replay.from_dict(document)
        character = replay.config["character"]
        if character is None and not args.factory:
            factory = partial(Game, GameSpec(load_ruleset(args.ruleset)))
        else:
            factory = factories[character]
        if "failure" in document:
            if document.get("factory") != args.factory:
                parser.error("replay requires the original factory builder")
            failure = check_trace(
                factory, replay, document["max_steps"], source_hash=digest
            )
            print(json.dumps({"observed": failure, "expected": document["failure"]}))
            return int(failure != document["failure"])
        game = replay.play(factory)
        print(
            json.dumps(
                {
                    "state_hash": game.state_hash(),
                    "terminal": game.is_terminal(),
                    "scores": game.scores().tolist(),
                }
            )
        )
        return 0
    try:
        check_output(args.ruleset, args.failure_file)
    except ValueError as exc:
        parser.error(str(exc))
    characters = list(factories)
    jobs = [(characters[i % len(characters)], args.seed + i) for i in range(args.games)]
    run = partial(
        fuzz_game, factories=factories, max_steps=args.max_steps, source_hash=digest
    )
    with map_games(run, jobs, args.procs) as results:
        for failure in results:
            if failure is not None:
                save_json(args.failure_file, {**failure, "factory": args.factory})
                print(f"failure at seed {failure['seed']}: {args.failure_file}")
                return 1
    print(f"{len(jobs)} games passed")
    return 0
