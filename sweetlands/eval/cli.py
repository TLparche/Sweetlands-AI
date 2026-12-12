import argparse
from pathlib import Path

from .common import TOY, character_factories, check_output, save_json
from .harness import evaluate, format_table


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evaluate solo policies")
    parser.add_argument("--ruleset", type=Path)
    parser.add_argument(
        "--factory", help="module:builder accepting (ruleset, character_id)"
    )
    parser.add_argument(
        "--agent",
        choices=("random", "greedy", "rollout", "policy", "search"),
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
    parser.add_argument("--thresholds", type=float, nargs="+", default=[])
    parser.add_argument("--quantiles", type=float, nargs="+", default=[0.1, 0.5, 0.9])
    parser.add_argument(
        "--checkpoint", help="optional checkpoint identifier for the report"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.agent in ("policy", "search"):
        if not args.checkpoint:
            parser.error("checkpoint agents require --checkpoint")
        if args.ruleset is None:
            from sweetlands.paths import private_dir
            from sweetlands.ruleset.stage import effective_dir

            saved_rules = Path(args.checkpoint).parent / "ruleset"
            args.ruleset = (
                saved_rules if saved_rules.is_dir() else effective_dir(private_dir())
            )
        args.factory = args.factory or "sweetlands.engine.solo:build_factory"
    else:
        args.ruleset = args.ruleset or TOY
    seeds = args.seeds or range(args.seed, args.seed + args.games)
    try:
        check_output(args.ruleset, args.output)
        digest, factories = character_factories(args.ruleset, args.factory)
        result = evaluate(
            factories,
            seeds,
            ruleset_hash=digest,
            agent=args.agent,
            procs=args.procs,
            rollouts=args.rollouts,
            thresholds=args.thresholds,
            quantiles=args.quantiles,
            checkpoint=args.checkpoint,
        )
    except ValueError as exc:
        parser.error(str(exc))
    result["factory"] = args.factory
    save_json(args.output, result)
    print(format_table(result))
    return 0
