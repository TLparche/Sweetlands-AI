import json
from collections import defaultdict

import numpy as np

from sweetlands.engine.components import for_players
from sweetlands.engine.layout import GameSpec, Topology
from sweetlands.engine.state import State
from sweetlands.extract.geometry import DIRECTIONS
from sweetlands.paths import private_dir


class BoardSpec(GameSpec):
    def __init__(self, ruleset, geometry=None, extra_actions=()):
        side = ruleset.maps[0].sides[0]
        settings = ruleset.rounds.solo
        if settings is None:
            raise ValueError("solo schedule is missing")
        if geometry is None and side.geometry_id:
            with (private_dir() / "inventory" / "geometry.json").open(
                encoding="utf-8"
            ) as stream:
                geometry = json.load(stream)
        if geometry is not None and "maps" in geometry:
            geometry = geometry["maps"][side.geometry_id]
        self.groups = tuple(sorted(settings.columns))
        self.faces = defaultdict(list)
        for i, face in enumerate(settings.faces):
            self.faces[face.terrain].append(i)
        positions = {h.id: (h.x, h.y) for h in side.hexes}
        capitals = {f"capital:{i}": xy for i, xy in enumerate(side.capitals or [])}
        positions.update(capitals)
        by_position = {xy: key for key, xy in positions.items()}
        if geometry is None:
            topology = Topology.from_axial((k, *v) for k, v in positions.items())
            pairs = {
                tuple(sorted((xy, (xy[0] + dx, xy[1] + dy))))
                for xy in positions.values()
                for dx, dy in DIRECTIONS
            }
            edge_positions = dict(
                zip((e for e, _ in topology.edges), sorted(pairs), strict=True)
            )
        else:
            cells = {k: tuple(v["axial"]) for k, v in geometry["hexes"].items()}
            if any(cells.get(h.id) != (h.x, h.y) for h in side.hexes) or set(cells) != {
                h.id for h in side.hexes
            }:
                raise ValueError("geometry and ruleset cells differ")
            edge_positions = {
                k: tuple(tuple(v) for v in row["virtual_sides"])
                for k, row in sorted(geometry["edges"].items())
            }
            topology = Topology(
                tuple(sorted((k, *xy) for k, xy in positions.items())),
                tuple(
                    (k, tuple(by_position[v] for v in pair if v in by_position))
                    for k, pair in edge_positions.items()
                ),
                tuple(
                    (k, tuple(geometry["edges"][k]["vertices"])) for k in edge_positions
                ),
            )
        actions = [
            *(("support", str(i)) for i in range(len(settings.support))),
            *(("flip", t.id) for t in ruleset.tech_tiles),
            *(("tech", t.id) for t in ruleset.tech_tiles),
            *(("group", g) for g in self.groups),
            *(("face", str(i)) for i in range(len(settings.faces))),
            *(("install", g) for g in self.groups),
            ("decline",),
            ("mixed", "terrain"),
            ("mixed", "road"),
            *(("from_hand", c.id) for c in ruleset.cards),
            *(("disc", s.id, t.id) for s in ruleset.spaces for t in s.slots),
            *(
                ("row", slot)
                for slot in sorted(
                    {
                        s.id
                        for b in ruleset.personal_boards
                        for r in b.rows
                        for s in r.slots
                    }
                )
            ),
            ("marker", "0"),
            ("marker", "1"),
        ]
        card_actions = [
            ("accept",),
            ("shuffle_empty",),
            *(("search", c.id) for c in ruleset.cards),
            *(
                ("ability", str(i))
                for i in range(
                    max(
                        (
                            sum(a.trigger == "immediate" for a in c.abilities)
                            for c in ruleset.cards
                        ),
                        default=0,
                    )
                )
            ),
        ]
        super().__init__(
            ruleset,
            topology,
            players=ruleset.meta.players[0],
            procedure_actions=sorted(actions)
            + sorted(card_actions)
            + sorted(extra_actions),
        )
        self.settings = self.rules.rounds.solo
        self.special_terrain = {
            i
            for i, terrain in enumerate(self.rules.terrain_types)
            if (
                terrain.special
                if terrain.special is not None
                else len(self.faces[terrain.id]) > 1
            )
        }
        self.side = self.rules.maps[0].sides[0]
        self.capitals = frozenset(self.hexes[k] for k in capitals)
        self.capital_mask = np.array(
            [i in self.capitals for i in range(len(self.hexes))]
        )
        self.passive = [
            (section, i, a)
            for section in (
                "characters",
                "personal_boards",
                "cards",
                "tech_tiles",
                "support_tiles",
                "buildings",
            )
            for i, item in enumerate(getattr(self.rules, section))
            for a in item.abilities
            if a.trigger == "ongoing" and getattr(item, "enabled", True)
        ]
        self.incident = [set() for _ in self.hexes]
        self.neighbors = [set() for _ in self.hexes]
        self.edge_cells = []
        self.edge_neighbors = [set() for _ in self.edges]
        vertices = defaultdict(set)
        for edge, ends in topology.endpoints:
            for v in ends:
                vertices[v].add(self.edges[edge])
        for edges in vertices.values():
            for e in edges:
                self.edge_neighbors[e].update(edges - {e})
        for key, adj in topology.edges:
            e = self.edges[key]
            cells = {self.hexes[c] for c in adj}
            self.edge_cells.append(cells)
            for h in cells:
                self.incident[h].add(e)
                self.neighbors[h].update(cells - {h})
        self.capital_boundary = set().union(*(self.incident[h] for h in self.capitals))
        self.start_edges = {
            neighbor
            for edge in self.capital_boundary
            for neighbor in self.edge_neighbors[edge]
            if neighbor not in self.capital_boundary
        }
        self.draw_zones = []
        for xy in self.side.draw_zones or []:
            edges = {self.edges[k] for k, pair in edge_positions.items() if xy in pair}
            cells = set().union(*(self.edge_cells[e] for e in edges))
            self.draw_zones.append((cells, edges))
        self.ports = [
            tuple(self.hexes[k] for k in group) for group in self.side.ports or []
        ]
        self.rows = [
            {r.building: r for r in board.rows} for board in self.rules.personal_boards
        ]
        self.row_slots = {
            k: i
            for i, k in enumerate(
                sorted(
                    {
                        (row.building, slot.id)
                        for board in self.rules.personal_boards
                        for row in board.rows
                        for slot in row.slots
                    }
                )
            )
        }
        self.card_icons = [
            {icon: c.icons.count(icon) for icon in set(c.icons)}
            for c in self.rules.cards
        ]


class SoloSpec(BoardSpec):
    def __init__(self, ruleset, geometry=None):
        super().__init__(for_players(ruleset, 1), geometry)


class SoloState(State):
    def board_for(self, player):
        return self

    @property
    def personal(self):
        return self

    extra = (
        "flipped",
        "eligible",
        "face",
        "active_zones",
        "row_taken",
        "second",
        "flips_used",
        "installed",
        "support_board",
        "tokens",
        "pass_icons",
        "breakdown",
    )
    arrays = State.arrays + extra + ("deck_top",)
    __slots__ = extra + ("deck_top",)

    def __init__(self, spec, players, seed):
        super().__init__(spec, players, seed)
        self.deck_top = np.array([-1], dtype=np.int32)
        self.flipped = np.zeros(len(spec.hexes), dtype=bool)
        self.eligible = self.flipped.copy()
        self.face = np.full(len(spec.hexes), -1, dtype=np.int32)
        self.active_zones = np.zeros(len(spec.draw_zones), dtype=bool)
        self.row_taken = np.zeros(len(spec.row_slots), dtype=bool)
        self.second = np.full(len(spec.rules.tracks), -1, dtype=np.int32)
        self.flips_used = np.zeros(len(spec.rules.tech_tiles), dtype=bool)
        self.installed = np.full(len(spec.rules.cards), -1, dtype=np.int32)
        self.support_board = np.full(
            sum(map(len, spec.settings.support)), -1, dtype=np.int32
        )
        self.tokens = np.full(3, -1, dtype=np.int32)
        self.pass_icons = np.zeros(2, dtype=np.int32)
        self.breakdown = np.zeros(len(spec.rules.scoring), dtype=np.int64)
