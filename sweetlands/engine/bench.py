import argparse
import random
from pathlib import Path
from statistics import median
from time import perf_counter

from sweetlands.ruleset import load_ruleset

from .game import CHANCE, Game
from .layout import GameSpec


def benchmark(spec, games, seed):
    policy = random.Random(seed)
    steps = 0
    start = perf_counter()
    for i in range(games):
        game = Game(spec, seed + i)
        while not game.is_terminal():
            if game.current_actor == CHANCE:
                game.sample_chance()
            else:
                game.apply(policy.choice(game.legal_actions()))
            steps += 1
    elapsed = perf_counter() - start
    game = Game(spec, seed)
    samples = []
    for _ in range(5):
        start = perf_counter()
        for _ in range(1000):
            game.clone()
        samples.append((perf_counter() - start) / 1000)
    return steps, steps / elapsed, games / elapsed, median(samples) * 1e6


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--games", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--ruleset",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "tests/fixtures/ruleset_toy",
    )
    args = parser.parse_args()
    if args.games <= 0:
        parser.error("--games must be positive")
    spec = GameSpec(load_ruleset(args.ruleset))
    steps, decisions, games, clone = benchmark(spec, args.games, args.seed)
    print(
        f"{args.games} games, {steps} decisions, {decisions:.0f} decisions/s, "
        f"{games:.1f} games/s, {clone:.2f} us/clone"
    )


if __name__ == "__main__":
    main()
