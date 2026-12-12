from collections import Counter, defaultdict

import numpy as np

from sweetlands.ruleset.models import Selector


class PassBoundary:
    def __init__(self, game, progress):
        self.game = game
        self.progress = progress
        self.original = game.procedure

    def __getattr__(self, key):
        return getattr(self.original, key)

    def advance(self, game, key, player):
        name = key[0] if isinstance(key, tuple) else key
        if game is self.game and name == "next" and game.state.passed[player]:
            self.progress.rounds[str(game.state.round)] = self.progress.snapshot(game)
        self.original.advance(game, key, player)


class Progress:
    def __init__(self, game):
        self.rounds = {}
        self.first = {}
        self.cleanup = Counter()
        self.counts = Counter(
            dict.fromkeys(
                (
                    "played",
                    "discard.cost",
                    "discard.free",
                    "discard.other",
                    "discard.cleanup",
                    "turns",
                    "actions",
                    "second_slot",
                    "blocked_second_slot",
                ),
                0,
            )
        )
        self.origin = None
        self.cities = Selector(id="cities", metric="city_components")
        self.ports = Selector(id="ports", metric="connected_ports")
        self.second = {
            (space.id, space.slots[1].id): game.spec.slot_index[
                space.id, space.slots[0].id
            ]
            for space in game.rules.spaces
            if len(space.slots) > 1
        }

    def snapshot(self, game):
        s, rules, spec = game.state, game.rules, game.spec
        result = dict(self.counts)
        result.update(
            terrain=int(np.count_nonzero(s.terrain[0] >= 0)),
            roads=int(s.roads[0].sum()),
            buildings=int(np.count_nonzero(s.buildings[0] >= 0)),
            rabbits=int(s.rabbits[0].sum()),
            diamonds=int(s.diamonds[0]),
            cities=game.procedure.count(game, 0, self.cities),
            ports=game.procedure.count(game, 0, self.ports),
            wonder=s.modifiers[0].get("wonder", 0),
            automated=int(np.count_nonzero(s.installed >= 0)),
        )
        for i, building in enumerate(rules.buildings):
            n = int(np.count_nonzero(s.buildings[0] == i))
            result["building." + building.id] = n
            if building.category == "tower":
                self.milestone(result, "tower_round." + building.id, n, s.round)
        for i, resource in enumerate(rules.resources):
            result["income." + resource.id] = int(s.income[0, i])
            result["holding." + resource.id] = int(s.resources[0, i])
        for i, kind in enumerate(rules.score_kinds):
            result["points." + kind.id] = int(s.points[0, i])
        zero = 0
        for i, track in enumerate(rules.tracks):
            if track.group not in spec.groups:
                continue
            pos = int(s.tracks[0, i])
            result["position." + track.id] = pos
            result["band." + track.id] = sum(pos >= n for n in track.bands or ())
            zero += pos == 0
        result["zero_tracks"] = zero
        for i, group in enumerate(spec.groups):
            result["automated." + spec.settings.columns[group]] = int(
                np.count_nonzero(s.installed == i)
            )
        for i, tile in enumerate(rules.tech_tiles):
            if tile.enabled:
                self.milestone(
                    result, "tech_round." + tile.id, s.tech_tiles[0, i], s.round
                )
        for i, active in enumerate(s.active_zones):
            self.milestone(result, f"zone_round.{i}", active, s.round)
        return result

    def milestone(self, result, key, reached, round_number):
        if reached:
            self.first.setdefault(key, int(round_number))
        result[key] = self.first.get(key)

    def step(self, game, action=None):
        s = game.state
        key = game.layout.decode(action) if action is not None else ()
        if key and s.stack[-1].kind == "TURN":
            self.origin = key[0]
            self.counts["turns"] += 1
            self.counts["actions"] += self.origin not in ("convert", "pass")
            self.counts["played"] += self.origin == "card"
            if self.origin == "space" or key[:2] == ("procedure", "disc"):
                first = self.second.get(key[-2:])
                if first is not None:
                    self.counts["second_slot"] += 1
                    self.counts["blocked_second_slot"] += int(s.occupancy[first] == -2)
        if key[:1] == ("discard",):
            if s.phase == "cleanup":
                reason = "cleanup"
                self.cleanup[s.round] += 1
            elif self.origin == "convert":
                reason = "free"
            elif game.in_payment:
                reason = "cost"
            else:
                reason = "other"
            self.counts["discard." + reason] += 1
        boundary = None
        if key == ("pass",) or s.passed[0]:
            boundary = PassBoundary(game, self)
            game.procedure = boundary
        try:
            if action is None:
                game.sample_chance()
            else:
                game.apply(action)
        finally:
            if boundary is not None:
                game.procedure = boundary.original

    def finish(self, game):
        final = self.snapshot(game)
        final.update(game.score_breakdown())
        final["score"] = int(game.scores()[0])
        previous = Counter()
        for number, row in self.rounds.items():
            for key in self.counts:
                row["round." + key] = row[key] - previous[key]
                previous[key] = row[key]
            row["round.discard.cleanup"] = self.cleanup[int(number)]
        return {"rounds": self.rounds, "final": final}


def progress_summary(rows, quantiles):
    stages = defaultdict(lambda: defaultdict(list))
    for row in rows:
        if progress := row.get("progress"):
            for stage, snapshot in [
                *progress["rounds"].items(),
                ("final", progress["final"]),
            ]:
                for key, value in snapshot.items():
                    column = stages[stage][key]
                    if value is not None:
                        column.append(value)
    return {
        stage: {
            key: {
                "n": len(values),
                "mean": float(np.mean(values)) if values else None,
                "quantiles": dict(
                    zip(map(str, quantiles), np.quantile(values, quantiles).tolist())
                )
                if values
                else {},
            }
            for key, values in columns.items()
        }
        for stage, columns in stages.items()
    }
