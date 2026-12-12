import random
from collections import defaultdict
from functools import partial
from time import perf_counter

import numpy as np

from sweetlands.engine import CHANCE
from sweetlands.engine.multi import MultiGame, MultiSpec
from sweetlands.ruleset import load_ruleset, ruleset_hash

from .common import engine_config, map_games
from .harness import summarize


def _greedy(game, choices, rng):
    player = game.current_actor
    best = None
    tied = []
    for action in choices:
        child = game.clone()
        child.apply(action)
        key = game.layout.decode(action)
        value = (child.scores()[player], key[0] != "convert")
        if best is None or value > best:
            best, tied = value, [action]
        elif value == best:
            tied.append(action)
    return rng.choice(tied)


def _episode(seed, spec, agent, options):
    game = MultiGame(spec, seed, **options)
    rng = random.Random(seed)
    decisions = 0
    start = perf_counter()
    while not game.is_terminal():
        if game.current_actor == CHANCE:
            game.sample_chance()
        else:
            legal = game.legal_actions()
            action = (
                rng.choice(legal) if agent == "random" else _greedy(game, legal, rng)
            )
            game.apply(action)
            decisions += 1
    seconds = perf_counter() - start
    winners = game.winners()
    state_hash = game.state_hash()
    return [
        {
            "character": game.rules.characters[game.state.characters[p]].id,
            "seat": p,
            "seed": seed,
            "score": float(score),
            "won": p in winners,
            "shared_win": len(winners) > 1 and p in winners,
            "state_hash": state_hash,
            "decisions": decisions,
            "seconds": seconds,
        }
        for p, score in enumerate(game.scores())
    ]


def evaluate_multi(
    directory,
    players,
    seeds,
    *,
    agent,
    procs,
    thresholds,
    quantiles,
    checkpoint=None,
    allow_duplicate_characters=False,
    characters=(),
):
    if agent not in ("random", "greedy"):
        raise ValueError("multiplayer supports random and greedy agents")
    seeds = list(seeds)
    if not seeds or min(seeds) < 0:
        raise ValueError("expected nonnegative seeds")
    if not all(np.isfinite(thresholds)) or not all(0 <= q <= 1 for q in quantiles):
        raise ValueError("invalid threshold or quantile")
    rules = load_ruleset(directory)
    spec = MultiSpec(rules, players)
    options = {
        "characters": tuple(characters),
        "allow_duplicate_characters": allow_duplicate_characters,
    }
    example = MultiGame(spec, seeds[0], **options)
    run = partial(_episode, spec=spec, agent=agent, options=options)
    start = perf_counter()
    with map_games(run, seeds, procs) as results:
        games = list(results)
    elapsed = perf_counter() - start
    rows = [row for game in games for row in game]
    characters = defaultdict(list)
    seats = defaultdict(list)
    for row in rows:
        characters[row["character"]].append(row)
        seats[row["seat"]].append(row)

    def summary(group):
        return {
            **summarize(group, thresholds, quantiles),
            "win_rate": sum(r["won"] for r in group) / len(group),
        }

    return {
        "ruleset_hash": ruleset_hash(rules),
        "players": players,
        "engine_configs": [engine_config(example)],
        "agent": agent,
        "seeds": seeds,
        "checkpoint": checkpoint,
        "processes": min(procs, len(seeds)),
        "episodes": rows,
        "overall": {**summary(rows), "games": len(games), "seat_results": len(rows)},
        "by_character": [
            {"character": c, **summary(group)} for c, group in characters.items()
        ],
        "by_seat": [{"seat": p, **summary(group)} for p, group in seats.items()],
        "games": len(games),
        "elapsed_seconds": elapsed,
        "games_per_second": len(games) / elapsed,
        "benchmark": {
            "decisions_per_second": sum(game[0]["decisions"] for game in games)
            / elapsed,
            "games_per_second": len(games) / elapsed,
        },
    }
