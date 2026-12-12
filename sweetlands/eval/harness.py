from collections import defaultdict
from functools import partial
from time import perf_counter

import numpy as np

from sweetlands.agents import GreedyAgent, RandomAgent, RolloutAgent
from sweetlands.agents.planning import LookaheadAgent
from sweetlands.engine import CHANCE
from sweetlands.engine.solo import SoloGame
from sweetlands.env import SearchState

from .common import engine_config, map_games
from .progress import Progress, progress_summary


def summarize(rows, thresholds, quantiles):
    scores = np.array([r["score"] for r in rows], dtype=float)
    progress = progress_summary(rows, quantiles)
    return {
        **({"progress": progress} if progress else {}),
        "games": len(rows),
        "mean": float(scores.mean()),
        "std": float(scores.std()),
        "quantiles": {str(q): float(np.quantile(scores, q)) for q in quantiles},
        "exceedance": {str(t): float(np.mean(scores > t)) for t in thresholds},
        "seconds_per_game": sum(r["seconds"] for r in rows) / len(rows),
        "decisions_per_game": sum(r["decisions"] for r in rows) / len(rows),
    }


def _episode(job, factories, make_agent, record_progress=True):
    character, seed = job
    start = perf_counter()
    game = factories[character](seed)
    policy = make_agent(seed)
    state = SearchState(game)
    progress = (
        Progress(game) if record_progress and isinstance(game, SoloGame) else None
    )
    decisions = 0
    while not game.is_terminal():
        if game.current_actor == CHANCE:
            if progress:
                progress.step(game)
            else:
                game.sample_chance()
        else:
            if hasattr(policy, "select_game_action"):
                action = policy.select_game_action(game)
            else:
                action = policy.select_action(state)
            if progress:
                progress.step(game, action)
            else:
                game.apply(action)
            decisions += 1
    return {
        "character": character,
        "seed": seed,
        "decisions": decisions,
        "score": float(game.scores()[0]),
        "state_hash": game.state_hash(),
        **({"progress": progress.finish(game)} if progress else {}),
        "seconds": perf_counter() - start,
    }


def evaluate(
    factories,
    seeds,
    *,
    ruleset_hash,
    agent="random",
    make_agent=None,
    procs=1,
    rollouts=1,
    thresholds=(),
    quantiles=(0.1, 0.5, 0.9),
    checkpoint=None,
    record_progress=True,
):
    seeds = list(seeds)
    if not factories or not seeds or any(seed < 0 for seed in seeds):
        raise ValueError("expected characters and nonnegative seeds")
    if rollouts < 1:
        raise ValueError("rollouts per action must be positive")
    if make_agent is None and agent in ("policy", "search"):
        from sweetlands.learn.checkpoint import CheckpointAgent

        if not checkpoint:
            raise ValueError("checkpoint agents require --checkpoint")
        make_agent = partial(CheckpointAgent, path=checkpoint, search=agent == "search")
    if make_agent is None:
        make_agent = {
            "random": RandomAgent,
            "greedy": GreedyAgent,
            "rollout": partial(RolloutAgent, k=rollouts),
            "lookahead": LookaheadAgent,
        }.get(agent)
        if make_agent is None:
            raise ValueError("unknown agent")
    thresholds, quantiles = list(thresholds), list(quantiles)
    if not all(np.isfinite(thresholds)) or not all(0 <= q <= 1 for q in quantiles):
        raise ValueError("invalid threshold or quantile")
    configs = []
    for character, make_game in factories.items():
        game = make_game(seeds[0])
        if game.players != 1:
            raise ValueError("expected one player")
        configs.append(
            {
                "character": character,
                "ruleset_hash": game.spec.ruleset_hash,
                **engine_config(game),
            }
        )
    jobs = [(character, seed) for character in factories for seed in seeds]
    run = partial(
        _episode,
        factories=factories,
        make_agent=make_agent,
        record_progress=record_progress,
    )
    start = perf_counter()
    with map_games(run, jobs, procs) as results:
        rows = list(results)
    elapsed = perf_counter() - start
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["character"]].append(row)
    return {
        "ruleset_hash": ruleset_hash,
        "engine_configs": configs,
        "seeds": seeds,
        "agent": agent,
        "rollouts": rollouts if agent == "rollout" else None,
        "checkpoint": checkpoint,
        "processes": min(procs, len(jobs)),
        "episodes": rows,
        "overall": summarize(rows, thresholds, quantiles),
        "by_character": [
            {"character": c, **summarize(group, thresholds, quantiles)}
            for c, group in grouped.items()
        ],
        "elapsed_seconds": elapsed,
        "games_per_second": len(rows) / elapsed,
    }


def format_table(result):
    overall = result["overall"]
    seats = result.get("by_seat")
    rows = (
        [{"character": str(row["seat"] + 1), **row} for row in seats]
        if seats
        else result["by_character"]
    )
    columns = [
        "좌석" if seats else "캐릭터",
        "판수",
        "평균",
        "표준편차",
        *[f"Q{q}" for q in overall["quantiles"]],
        *[f"P(점수>{t})" for t in overall["exceedance"]],
        "초/판",
        "결정/판",
        *(["승률"] if seats else []),
    ]
    lines = ["\t".join(columns)]
    for row in [*rows, {"character": "전체", **overall}]:
        lines.append(
            "\t".join(
                [
                    str(row["character"] or "기본"),
                    str(row["games"]),
                    f"{row['mean']:.3f}",
                    f"{row['std']:.3f}",
                    *(f"{x:.3f}" for x in row["quantiles"].values()),
                    *(f"{x:.2%}" for x in row["exceedance"].values()),
                    f"{row['seconds_per_game']:.4f}",
                    f"{row['decisions_per_game']:.2f}",
                    *([f"{row['win_rate']:.2%}"] if seats else []),
                ]
            )
        )
    lines.append(f"처리량 {result['games_per_second']:.2f} 판/초")
    return "\n".join(lines)
