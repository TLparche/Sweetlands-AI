import hashlib
import json
import shlex
from dataclasses import dataclass

from sweetlands.extract.geometry import DIRECTIONS, _corners
from sweetlands.ruleset import Ruleset, canonical_json
from sweetlands.ruleset.dsl import Choice, Model

from .components import for_players


@dataclass(frozen=True, slots=True)
class Topology:
    cells: tuple[tuple[str, int, int], ...]
    edges: tuple[tuple[str, tuple[str, ...]], ...]
    endpoints: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def __post_init__(self):
        keys = {cell for cell, _, _ in self.cells}
        if len(keys) != len(self.cells) or len(
            {(x, y) for _, x, y in self.cells}
        ) != len(keys):
            raise ValueError("duplicate cell")
        if len({key for key, _ in self.edges}) != len(self.edges):
            raise ValueError("duplicate edge")
        if any(set(sides) - keys for _, sides in self.edges):
            raise ValueError("unknown incident cell")
        if set(dict(self.endpoints)) - set(dict(self.edges)):
            raise ValueError("unknown edge at vertex")

    @classmethod
    def from_axial(cls, cells):
        cells = tuple(sorted(cells))
        sides = {}
        for cell, x, y in cells:
            for dx, dy in DIRECTIONS:
                pair = tuple(sorted(((x, y), (x + dx, y + dy))))
                sides.setdefault(pair, []).append(cell)
        edges = tuple(
            (f"edge:{i}", tuple(sides[key])) for i, key in enumerate(sorted(sides))
        )
        endpoints = tuple(
            (edge, tuple(f"vertex:{x}:{y}" for x, y in _corners(*pair)))
            for (edge, _), pair in zip(edges, sorted(sides), strict=True)
        )
        return cls(cells, edges, endpoints)

    @classmethod
    def from_geometry(cls, graph):
        cells = tuple(
            sorted((key, *row["axial"]) for key, row in graph["hexes"].items())
        )
        edges = tuple(
            sorted(
                (key, tuple(h for h in row["hexes"] if h is not None))
                for key, row in graph["edges"].items()
            )
        )
        endpoints = tuple(
            (key, tuple(graph["edges"][key].get("vertices", ()))) for key, _ in edges
        )
        return cls(cells, edges, endpoints)


class ActionLayout:
    def __init__(self, groups):
        actions = []
        self.segments = {}
        for kind, entries in groups.items():
            start = len(actions)
            actions.extend((kind, *args) for args in entries)
            self.segments[kind] = range(start, len(actions))
        self.actions = tuple(actions)
        self.indices = {key: i for i, key in enumerate(actions)}
        if len(self.indices) != len(actions):
            raise ValueError("duplicate action")

    def __len__(self):
        return len(self.actions)

    def encode(self, *key):
        return self.indices[key]

    def decode(self, action):
        if not 0 <= action < len(self):
            raise ValueError("action out of bounds")
        return self.actions[action]

    def describe(self, action):
        return shlex.join(self.decode(action))

    def parse(self, description):
        return self.encode(*shlex.split(description))


def _choice_width(node):
    if isinstance(node, Model):
        fields = (getattr(node, key) for key in type(node).model_fields)
        width = len(node.options) if isinstance(node, Choice) else 0
        return max(width, max(map(_choice_width, fields), default=0))
    if isinstance(node, (list, tuple)):
        return max(map(_choice_width, node), default=0)
    return 0


class GameSpec:
    def __init__(self, ruleset, topology=None, *, procedure_actions=(), players=1):
        ruleset = for_players(ruleset, players)
        data = canonical_json(ruleset)
        self.rules = r = Ruleset.model_validate_json(data)
        self.ruleset_hash = hashlib.sha256(data.encode()).hexdigest()
        sections = (
            "resources",
            "score_kinds",
            "terrain_types",
            "buildings",
            "tracks",
            "cards",
            "characters",
            "personal_boards",
            "tech_tiles",
            "support_tiles",
            "selectors",
            "conversions",
            "solo_decks",
            "spaces",
        )
        self.index = {
            s: {item.id: i for i, item in enumerate(getattr(r, s))} for s in sections
        }
        side = r.maps[0].sides[0] if r.maps else None
        tiles = {(h.x, h.y): h for h in side.hexes} if side else {}
        if topology is None:
            topology = Topology.from_axial((h.id, *pos) for pos, h in tiles.items())
        elif isinstance(topology, dict):
            topology = Topology.from_geometry(topology)
        self.topology = topology
        self.hexes = {h: i for i, (h, _, _) in enumerate(topology.cells)}
        self.edges = {e: i for i, (e, _) in enumerate(topology.edges)}
        self.tiles = tuple(tiles.get((x, y)) for _, x, y in topology.cells)
        self.ground = tuple(
            self.index["terrain_types"][tile.terrain] if tile else -1
            for tile in self.tiles
        )
        self.slots = [(space, slot) for space in r.spaces for slot in space.slots]
        self.slot_index = {(s.id, t.id): i for i, (s, t) in enumerate(self.slots)}
        self.levels = [{level.position: level for level in t.levels} for t in r.tracks]
        self.track_limit = [max(levels, default=0) for levels in self.levels]
        self.blocks = [(d.id, c.id) for d in r.solo_decks for c in d.cards]
        self.block_ids = {key: i for i, key in enumerate(self.blocks)}
        width = range(_choice_width(r))
        procedure_actions = tuple(tuple(key) for key in procedure_actions)
        self.layout = ActionLayout(
            {
                "space": self.slot_index,
                "card": [(c.id,) for c in r.cards],
                "pass": [()],
                "convert": [(c.id,) for c in r.conversions],
                "discard": [(c.id,) for c in r.cards],
                "pay_choice": [(str(i),) for i in width],
                "terrain": [(h, t.id) for h in self.hexes for t in r.terrain_types],
                "road": [(e,) for e in self.edges],
                "build": [(b.id, h) for b in r.buildings for h in self.hexes],
                "track": [(t.id,) for t in r.tracks],
                "choice": [(str(i),) for i in width],
                "target": [(h,) for h in self.hexes],
                "stop": [()],
                "draw_one": [()],
                "chance_card": [(c.id,) for c in r.cards],
                "chance_block": self.blocks,
                "procedure": procedure_actions,
            }
        )
        signature = (
            self.ruleset_hash,
            topology.cells,
            topology.edges,
            topology.endpoints,
            procedure_actions,
        )
        self.signature = hashlib.sha256(json.dumps(signature).encode()).hexdigest()
