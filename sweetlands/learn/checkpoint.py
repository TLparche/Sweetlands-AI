import os
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import torch

from .features import Encoder, structure
from .model import Network
from .search import gumbel_search, searchable


def save(path, model, info):
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        torch.save({"info": info, "weights": model.state_dict()}, temp)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def restore(path, game, device):
    data = torch.load(path, map_location="cpu", weights_only=True)
    info = data["info"]
    if (
        info["signature"] != game.spec.signature
        or info["ruleset_hash"] != game.spec.ruleset_hash
    ):
        raise ValueError("checkpoint and engine specification differ")
    if "plan_hints" in info:
        from sweetlands.engine.solo import SoloGame

        from .plan_features import PlanEncoder

        encode = PlanEncoder(game.spec, info["plan_hints"])
        available = info["plan_hints"]["fixed"]
        if game.rules.characters[game.state.characters[0]].id not in available:
            game = SoloGame(game.spec, 0, character=next(iter(available)))
    else:
        encode = Encoder(game.spec)
    model = Network(
        structure(game.spec),
        encode(game),
        info["boundaries"],
        info["center"],
        info["scale"],
        info["width"],
        len(info.get("plan_classes", ())),
    )
    model.load_state_dict(data["weights"])
    return model.to(device).eval(), encode, info


@lru_cache(maxsize=2)
def _cached(path, modification, signature, device, spec):
    from sweetlands.engine.solo import SoloGame

    return restore(path, SoloGame(spec, 0), device)


class CheckpointAgent:
    def __init__(self, seed, *, path, search=False, device="cpu"):
        self.path, self.device = Path(path), device
        self.search = search
        self.rng = np.random.default_rng(0)
        self.bundle = None

    def _load(self, game):
        if self.bundle is None:
            torch.set_num_threads(1)
            self.bundle = _cached(
                self.path,
                self.path.stat().st_mtime_ns,
                game.spec.signature,
                self.device,
                game.spec,
            )
        return self.bundle

    def ranked_actions(self, game):
        model, encode, _ = self._load(game)
        row = encode(game)
        (pred,) = model.predict([row])
        return row["actions"][np.argsort(-pred[0], kind="stable")].tolist()

    def select_game_action(self, game):
        from collections import Counter
        from time import perf_counter

        model, encode, info = self._load(game)
        start = perf_counter()
        row = encode(game)
        (pred,) = model.predict([row])
        i = int(pred[0].argmax())
        if self.search and len(row["actions"]) > 1 and searchable(game):
            i, _ = gumbel_search(
                game,
                row,
                pred,
                encode,
                model.predict,
                self.rng,
                Counter(),
                model.center,
                model.scale,
                info["simulations"],
                info["candidates"],
                deadline=start + 1.0,
                potential=float(game.scores()[0]) if info.get("shaping") else None,
            )
        return int(row["actions"][i])


class CheckpointRolloutAgent:
    def __init__(self, seed, *, path, seconds=1.0, candidates=3):
        from sweetlands.agents.improvement import TerminalSearch

        self.policy = CheckpointAgent(seed, path=path)
        self.search = TerminalSearch(seed, seconds=seconds, candidates=candidates)
        self.stats = self.search.stats

    def select_game_action(self, game):
        return self.search.select(game, self.policy)
