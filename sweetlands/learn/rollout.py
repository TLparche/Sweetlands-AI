from collections import Counter
from dataclasses import dataclass, field
from time import perf_counter

import numpy as np

from sweetlands.agents import GreedyAgent
from sweetlands.agents.strategy import StrategyAgent
from sweetlands.engine import CHANCE
from sweetlands.engine.solo import SoloGame, SoloSpec
from sweetlands.ruleset import load_ruleset

from .features import Encoder
from .search import gumbel_search, searchable, softmax


@dataclass
class Episode:
    character: str
    seed: int
    rows: list = field(default_factory=list)
    choices: list = field(default_factory=list)
    log_probs: list = field(default_factory=list)
    values: list = field(default_factory=list)
    targets: list = field(default_factory=list)
    latency: list = field(default_factory=list)
    stats: Counter = field(default_factory=Counter)
    score: float = 0
    potentials: list = field(default_factory=list)


def play(spec, encode, infer, mode, character, seed, policy_seed, config):
    rng = np.random.default_rng(policy_seed)
    teacher = None
    if mode == "imitate":
        if "teacher_profile" in config:
            teacher = StrategyAgent(
                policy_seed, config["teacher_profile"]
            ).select_game_action
        else:
            teacher = GreedyAgent(policy_seed).select_action
    game = SoloGame(spec, seed, character=character)
    ep = Episode(character, seed)
    while not game.is_terminal():
        if game.current_actor == CHANCE:
            game.sample_chance()
            continue
        start = perf_counter()
        row = encode(game)
        actions = row["actions"]
        target = None
        if config.get("shaping"):
            ep.potentials.append(float(game.scores()[0]))
        if teacher:
            action = teacher(game)
            i = int(np.searchsorted(actions, action))
            logp, v = 0.0, 0.0
        else:
            (pred,) = infer([row])
            prior, v = pred
            if mode == "exit" and len(actions) > 1 and searchable(game):
                ep.stats["roots"] += 1
                i, target = gumbel_search(
                    game,
                    row,
                    pred,
                    encode,
                    infer,
                    rng,
                    ep.stats,
                    config["center"],
                    config["scale"],
                    config["simulations"],
                    config["candidates"],
                    potential=ep.potentials[-1] if ep.potentials else None,
                )
            else:
                i = int(rng.choice(len(actions), p=softmax(prior)))
            logp = prior[i]
        ep.latency.append(perf_counter() - start)
        ep.rows.append(row)
        ep.choices.append(i)
        ep.values.append(v)
        ep.log_probs.append(logp)
        ep.targets.append(target)
        game.apply(int(actions[i]))
    ep.score = float(game.scores()[0])
    return ep


def worker(pipe, directory):
    import traceback

    try:
        spec = SoloSpec(load_ruleset(directory))
        encode = Encoder(spec)

        def infer(rows):
            pipe.send(("infer", rows))
            return pipe.recv()

        while (job := pipe.recv()) is not None:
            pipe.send(("episode", play(spec, encode, infer, *job)))
    except (EOFError, BrokenPipeError):
        pass
    except (
        RuntimeError,
        ValueError,
        ArithmeticError,
        KeyError,
        IndexError,
        OSError,
        TypeError,
    ):
        pipe.send(("error", traceback.format_exc()))
    finally:
        pipe.close()
