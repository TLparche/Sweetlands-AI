import argparse
import hashlib
import json
from functools import partial
from pathlib import Path

from sweetlands.paths import private_dir
from sweetlands.ruleset.stage import effective_dir

from .common import TOY, character_factories, check_output, save_json
from .harness import evaluate, format_table
from .multi import evaluate_multi


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evaluate game policies")
    parser.add_argument("--ruleset", type=Path)
    parser.add_argument("--players", type=int, choices=range(1, 5), default=1)
    parser.add_argument(
        "--characters", nargs="+", help="character ID for each multiplayer seat"
    )
    parser.add_argument("--allow-duplicate-characters", action="store_true")
    parser.add_argument(
        "--factory", help="module:builder accepting (ruleset, character_id)"
    )
    parser.add_argument(
        "--agent",
        choices=(
            "random",
            "greedy",
            "rollout",
            "lookahead",
            "strategy",
            "policy",
            "search",
        ),
        default="random",
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--seeds", type=int, nargs="+")
    selection.add_argument("--games", type=int, default=1, help="games per character")
    parser.add_argument(
        "--seed", type=int, default=0, help="first seed in a contiguous set"
    )
    parser.add_argument("--procs", type=int, default=1)
    parser.add_argument("--rollouts", type=int, default=1)
    parser.add_argument("--strategy-config", type=Path)
    parser.add_argument("--thresholds", type=float, nargs="+", default=[])
    parser.add_argument("--quantiles", type=float, nargs="+", default=[0.1, 0.5, 0.9])
    parser.add_argument(
        "--checkpoint", help="optional checkpoint identifier for the report"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if (args.agent == "strategy") != bool(args.strategy_config):
        parser.error("--agent strategy requires --strategy-config")
    if args.agent in ("lookahead", "strategy"):
        if args.players != 1:
            parser.error("the selected agent requires a solo game")
        args.ruleset = args.ruleset or effective_dir(private_dir())
        args.factory = args.factory or "sweetlands.engine.solo:build_factory"
    if args.agent in ("policy", "search"):
        if args.players > 1:
            parser.error("checkpoint agents support solo evaluation only")
        if not args.checkpoint:
            parser.error("checkpoint agents require --checkpoint")
        if args.ruleset is None:
            saved_rules = Path(args.checkpoint).parent / "ruleset"
            args.ruleset = (
                saved_rules if saved_rules.is_dir() else effective_dir(private_dir())
            )
        args.factory = args.factory or "sweetlands.engine.solo:build_factory"
    seeds = args.seeds or range(args.seed, args.seed + args.games)
    try:
        if args.ruleset is None:
            args.ruleset = TOY if args.players == 1 else effective_dir(private_dir())
        check_output(args.ruleset, args.output)
        options = {
            "agent": args.agent,
            "procs": args.procs,
            "thresholds": args.thresholds,
            "quantiles": args.quantiles,
            "checkpoint": args.checkpoint,
        }
        if args.players > 1:
            if args.factory:
                raise ValueError(
                    "custom solo factory supplied for multiplayer evaluation"
                )
            result = evaluate_multi(
                args.ruleset,
                args.players,
                seeds,
                **options,
                characters=args.characters or (),
                allow_duplicate_characters=args.allow_duplicate_characters,
            )
        else:
            if args.characters or args.allow_duplicate_characters:
                raise ValueError("seat configuration requires multiplayer evaluation")
            digest, factories = character_factories(args.ruleset, args.factory)
            if args.agent == "strategy":
                from sweetlands.agents.strategy import StrategyAgent

                raw = args.strategy_config.read_bytes()
                profile = json.loads(raw)
                characters = profile["characters"]
                if not characters or set(characters) - factories.keys():
                    raise ValueError("unknown or empty teacher character set")
                factories = {ch: factories[ch] for ch in characters}
                options["make_agent"] = partial(StrategyAgent, config=profile)
            result = evaluate(
                factories, seeds, ruleset_hash=digest, rollouts=args.rollouts, **options
            )
            if args.agent == "strategy":
                result["strategy_sha256"] = hashlib.sha256(raw).hexdigest()
    except ValueError as exc:
        parser.error(str(exc))
    result["factory"] = args.factory
    save_json(args.output, result)
    print(format_table(result))
    return 0
