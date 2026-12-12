from types import SimpleNamespace

import numpy as np

from sweetlands.engine.components import for_players
from sweetlands.engine.solo.spec import BoardSpec, SoloState
from sweetlands.extract.geometry import DIRECTIONS


class MultiSpec(BoardSpec):
    def __init__(self, ruleset, players, geometry=None):
        if players not in (2, 3, 4) or not ruleset.setup_by_players:
            raise ValueError("multiplayer requires a setup for two to four players")
        rules = for_players(ruleset, players)
        self.players = players
        required = {
            "milestone_claims",
            "turn_order",
            "personal_setup",
            "support_placement",
            "track_race",
            "final_ranking",
        }
        copy_targets = {
            key
            for space in rules.spaces
            for effect in space.rewards
            if effect.op == "copy_space"
            for key in effect.targets
        }
        super().__init__(
            rules,
            geometry,
            [
                ("end_turn",),
                *(("starter", str(i)) for i in range(players)),
                *(("claim", m.id) for m in rules.milestones if hasattr(m, "opposite")),
                *(("copy", key) for key in copy_targets),
            ],
        )
        self.setup = self.rules.setup_by_players[0]
        self.policies = {p.kind: p for p in self.rules.multiplayer or ()}
        if required - self.policies.keys():
            raise ValueError("missing multiplayer policies")
        self.milestones = {m.id: i for i, m in enumerate(self.rules.milestones)}
        self.pairs = sorted(
            {
                tuple(sorted((self.milestones[m.id], self.milestones[m.opposite])))
                for m in self.rules.milestones
            }
        )
        printed = {(x, y) for _, x, y in self.topology.cells} | set(
            self.side.draw_zones or ()
        )
        self.edge_hexes = [
            i
            for i, (_, x, y) in enumerate(self.topology.cells)
            if i not in self.capitals
            and any((x + dx, y + dy) not in printed for dx, dy in DIRECTIONS)
        ]
        race = self.policies["track_race"]
        self.race_tracks = {self.index["tracks"][k] for k in race.tracks}


class MultiState(SoloState):
    per_seat = tuple(
        name for name in SoloState.extra if name not in ("tokens", "support_board")
    )
    table = (
        "order",
        "pass_order",
        "track_first",
        "open_milestones",
        "owners",
        "final_tiles",
        "tile_scores",
    )
    arrays = SoloState.arrays + table
    __slots__ = (*table, "_personal")

    def __init__(self, spec, players, seed):
        super().__init__(spec, players, seed)
        for name in self.per_seat:
            setattr(self, name, np.tile(getattr(self, name), (players, 1)))
        self.tokens = np.full(players, -1, dtype=np.int32)
        self.order = np.arange(players)
        self.pass_order = np.full_like(self.order, -1)
        self.track_first = np.full(len(spec.rules.tracks), -1)
        self.open_milestones = np.zeros(len(spec.milestones), dtype=bool)
        self.owners = np.full(len(spec.milestones), -1)
        self.final_tiles = np.zeros(len(spec.rules.final_tiles), dtype=bool)
        self.tile_scores = np.zeros(
            (players, len(spec.rules.final_tiles)), dtype=np.int64
        )
        self._bind()

    def _bind(self):
        self._personal = tuple(
            SimpleNamespace(**{k: getattr(self, k)[p] for k in self.per_seat})
            for p in range(len(self.order))
        )

    @property
    def personal(self):
        return self._personal[self.turn]

    def board_for(self, player):
        return self._personal[player]

    def clone(self):
        other = super().clone()
        other._bind()
        return other

    def __getstate__(self):
        _, fields = super().__getstate__()
        del fields["_personal"]
        return fields

    def __setstate__(self, fields):
        for key, value in fields.items():
            setattr(self, key, value)
        self._bind()
