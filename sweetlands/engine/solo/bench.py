import argparse
import cProfile
import io
import json
import os
import pstats
import random
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from sweetlands.engine import CHANCE
from sweetlands.paths import private_dir
from sweetlands.ruleset import load_ruleset

from . import SoloGame, SoloSpec


def load_spec(directory, geometry):
    with Path(geometry).open(encoding="utf-8") as stream:
        return SoloSpec(load_ruleset(directory), json.load(stream))


def run(spec, samples, seed):
    decisions = 0
    scores = {}
    start = perf_counter()
    for character in spec.rules.characters:
        results = []
        for i in range(seed, seed + samples):
            policy = random.Random(i)
            game = SoloGame(spec, i, character=character.id)
            while not game.is_terminal():
                if game.current_actor == CHANCE:
                    game.sample_chance()
                else:
                    game.apply(policy.choice(game.legal_actions()))
                decisions += 1
            results.append(int(game.scores()[0]))
        scores[character.id] = {
            "mean": mean(results),
            "minimum": min(results),
            "maximum": max(results),
        }
    seconds = perf_counter() - start
    times = []
    for _ in range(5):
        start = perf_counter()
        for _ in range(1000):
            game.clone()
        times.append((perf_counter() - start) * 1000)
    games = samples * len(scores)
    return {
        "games": games,
        "decisions": decisions,
        "seconds": seconds,
        "decisions_per_second": decisions / seconds,
        "games_per_second": games / seconds,
        "decisions_per_game": decisions / games,
        "clone_microseconds": median(times),
        "scores": scores,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--ruleset", type=Path, default=os.environ.get("SWEETLANDS_RULESET")
    )
    parser.add_argument("--geometry", type=Path)
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--profile", action="store_true")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    spec = load_spec(
        args.ruleset or private_dir() / "work" / "t11" / "ruleset-stage",
        args.geometry or private_dir() / "inventory" / "geometry.json",
    )
    if args.profile:
        profile = cProfile.Profile()
        result = profile.runcall(run, spec, args.samples, args.seed)
        buf = io.StringIO()
        pstats.Stats(profile, stream=buf).strip_dirs().sort_stats(
            "cumtime"
        ).print_stats(18)
        print(buf.getvalue())
    else:
        result = run(spec, args.samples, args.seed)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
