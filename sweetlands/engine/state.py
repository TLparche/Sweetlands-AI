import hashlib
import json
from dataclasses import dataclass
from itertools import chain

import numpy as np
from numpy.random import PCG64, Generator

from sweetlands.ruleset.dsl import Model


@dataclass(frozen=True, slots=True)
class Frame:
    kind: str
    player: int
    params: tuple = ()
    remaining: int = 1
    minimum: int = 0
    free_used: int = 0


def _encode(value):
    if isinstance(value, Frame):
        return (
            value.kind,
            value.player,
            value.params,
            value.remaining,
            value.minimum,
            value.free_used,
        )
    if isinstance(value, Model):
        return value.model_dump(mode="json", exclude_defaults=True, by_alias=True)
    raise TypeError(type(value).__name__)


class State:
    arrays = (
        "occupancy",
        "resources",
        "income",
        "diamonds",
        "points",
        "hand",
        "tableau",
        "terrain",
        "buildings",
        "roads",
        "rabbits",
        "tracks",
        "passed",
        "discs",
        "draw_pile",
        "discard_pile",
        "block_pile",
        "characters",
        "boards",
        "tech_tiles",
        "support_tiles",
    )
    __slots__ = (*arrays, "round", "phase", "turn", "stack", "_rng", "log", "modifiers")

    def __init__(self, spec, players, seed):
        r = spec.rules
        self._rng = Generator(PCG64(seed))
        self.round = 1
        self.phase = "setup"
        self.turn = 0
        self.stack = []
        self.log = []
        self.modifiers = [{} for _ in range(players)]
        self.occupancy = np.full(len(spec.slots), -1, dtype=np.int32)
        for name, count in (
            ("resources", len(r.resources)),
            ("income", len(r.resources)),
            ("points", len(r.score_kinds)),
            ("hand", len(r.cards)),
            ("tableau", len(r.cards)),
            ("tracks", len(r.tracks)),
            ("tech_tiles", len(r.tech_tiles)),
            ("support_tiles", len(r.support_tiles)),
        ):
            setattr(self, name, np.zeros((players, count), dtype=np.int64))
        self.terrain = np.full((players, len(spec.hexes)), -1, dtype=np.int32)
        self.buildings = np.full_like(self.terrain, -1)
        self.roads = np.zeros((players, len(spec.edges)), dtype=bool)
        self.rabbits = np.zeros(self.terrain.shape, dtype=bool)
        self.passed = np.zeros(players, dtype=bool)
        self.diamonds = np.zeros(players, dtype=np.int64)
        self.discs = np.zeros(players, dtype=np.int64)
        self.characters = np.full(players, -1, dtype=np.int32)
        self.boards = np.full_like(self.characters, -1)
        self.draw_pile = np.array([int(c.enabled) for c in r.cards], dtype=np.int64)
        self.discard_pile = np.zeros_like(self.draw_pile)
        self.block_pile = np.ones(len(spec.blocks), dtype=bool)

    @property
    def rng(self):
        if isinstance(self._rng, dict):
            generator = Generator(PCG64(0))
            generator.bit_generator.state = self._rng
            self._rng = generator
        return self._rng

    def _rng_state(self):
        return (
            self._rng if isinstance(self._rng, dict) else self._rng.bit_generator.state
        )

    def clone(self):
        other = object.__new__(type(self))
        for name in self.arrays:
            setattr(other, name, getattr(self, name).copy())
        other.round, other.phase, other.turn = self.round, self.phase, self.turn
        other.stack = self.stack.copy()
        other.log = self.log.copy()
        other.modifiers = [d.copy() for d in self.modifiers]
        other._rng = self._rng_state()
        return other

    def state_hash(self, context=""):
        h = hashlib.sha256(context.encode())
        data = (
            self.round,
            self.phase,
            self.turn,
            self.stack,
            self.log,
            self.modifiers,
            self._rng_state(),
        )
        h.update(
            json.dumps(
                data, default=_encode, separators=(",", ":"), sort_keys=True
            ).encode()
        )
        for name in self.arrays:
            a = getattr(self, name)
            for dim in chain((a.ndim,), a.shape):
                h.update(dim.to_bytes(8, "little"))
            h.update(a.astype(a.dtype.newbyteorder("<"), copy=False).tobytes())
        return h.hexdigest()
