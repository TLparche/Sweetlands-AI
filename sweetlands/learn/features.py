import json
from functools import lru_cache
from zlib import crc32

import numpy as np

from sweetlands.engine.solo.digest import program_refs
from sweetlands.ruleset.dsl import Model


@lru_cache(maxsize=8192)
def symbol(text):
    return 1 + crc32(text.encode()) % 2047


def param_id(value, refs):
    if isinstance(value, Model):
        ref = refs.get(id(value))
        return (
            ref
            if ref is not None
            else value.model_dump(mode="json", exclude_defaults=True)
        )
    if isinstance(value, (list, tuple)):
        return [param_id(item, refs) for item in value]
    return value.item() if isinstance(value, np.generic) else value


def columns(observation, names):
    return np.column_stack([observation[name].ravel() for name in names]).astype(
        np.float32
    )


class Encoder:
    def __init__(self, spec):
        self.spec = spec
        self.refs = program_refs(spec)

    def __call__(self, game):
        obs = game.observe(0)
        actions = np.flatnonzero(obs["action_mask"]).astype(np.int32)
        if not len(actions):
            raise ValueError("expected a player decision with legal actions")
        cells = columns(obs, ("ground", "terrain", "buildings", "rabbits"))
        if "face" in obs:
            cells = np.column_stack(
                (cells, columns(obs, ("face", "flipped", "eligible")))
            )
        cards = columns(obs, ("hand", "tableau"))
        if "installed" in obs:
            cards = np.column_stack((cards, obs["installed"])).astype(np.float32)
        vector = [
            obs[key].ravel()
            for key in (
                "resources",
                "income",
                "tracks",
                "diamonds",
                "points",
                "passed",
                "discs",
                "round",
                "turn",
                "boards",
                "second",
                "row_taken",
                "support_board",
                "active_zones",
                "tech_tiles",
                "support_tiles",
                "flips_used",
                "tokens",
                "pass_icons",
                "breakdown",
            )
            if key in obs
        ]
        frames = []
        for depth, f in enumerate(reversed(game.state.stack)):
            params = () if f.kind.endswith("CHANCE") else param_id(f.params, self.refs)
            frames.append(
                (
                    symbol(f.kind),
                    symbol(json.dumps(params, sort_keys=True)),
                    f.remaining,
                    f.minimum,
                    f.free_used,
                    depth + 1,
                )
            )
        return {
            "cells": cells,
            "roads": obs["roads"].astype(np.float32),
            "slots": obs["occupancy"].astype(np.float32),
            "cards": cards,
            "vector": np.concatenate(vector, dtype=np.float32),
            "character": np.int32(game.state.characters[0] + 1),
            "phase": np.int32(symbol(str(obs["phase"].item()))),
            "frames": np.asarray(frames, dtype=np.int32),
            "actions": actions,
        }


def structure(spec):
    cells = len(spec.hexes)
    edges = len(spec.edges)
    incidence = np.zeros((edges, cells), dtype=np.float32)
    for e, adjacent in spec.topology.edges:
        for h in adjacent:
            incidence[spec.edges[e], spec.hexes[h]] = 1
    xy = np.asarray([row[1:] for row in spec.topology.cells], dtype=np.float32).reshape(
        -1, 2
    )
    card_meta = [
        [
            symbol(c.color),
            symbol(str(sorted(c.icons))),
            symbol(str([p.op for p in c.cost])),
            symbol(str([(a.trigger, a.effect.op) for a in c.abilities])),
        ]
        for c in spec.rules.cards
    ]
    slot_meta = [
        [
            symbol(s.id),
            symbol(t.id),
            symbol(str([p.op for p in s.cost + t.cost])),
            symbol(str([p.op for p in s.rewards + t.rewards])),
        ]
        for s, t in spec.slots
    ]
    parts, targets = [], []
    offsets = (1, 1 + cells, 1 + cells + edges, 1 + cells + edges + len(card_meta))
    for action in range(len(spec.layout)):
        key = spec.layout.decode(action)
        parts.append([symbol(v) for v in key])
        kind, *args = key
        dest = 0
        if kind in ("terrain", "target", "build"):
            dest = offsets[0] + spec.hexes[args[-1] if kind == "build" else args[0]]
        elif kind == "road":
            dest = offsets[1] + spec.edges[args[0]]
        elif kind in ("discard", "card", "chance_card") or key[:2] in (
            ("procedure", "from_hand"),
            ("procedure", "search"),
        ):
            dest = offsets[2] + spec.index["cards"][args[-1]]
        elif kind == "space" or key[:2] == ("procedure", "disc"):
            dest = offsets[3] + spec.slot_index[tuple(args[-2:])]
        targets.append(dest)
    width = max(map(len, parts))
    return {
        "incidence": incidence,
        "xy": xy,
        "card_meta": np.asarray(card_meta, dtype=np.int64).reshape(-1, 4),
        "slot_meta": np.asarray(slot_meta, dtype=np.int64).reshape(-1, 4),
        "action_parts": np.array([p + [0] * (width - len(p)) for p in parts]),
        "targets": np.array(targets),
        "characters": len(spec.rules.characters) + 1,
    }
