import numpy as np

from sweetlands.agents.portfolio import goal_distances

from .features import Encoder


class PlanEncoder(Encoder):
    def __init__(self, spec, hints):
        super().__init__(spec)
        self.hints = hints
        self.distances = goal_distances(spec).T.astype(np.float32)
        self.routes = {}
        self.card_ops = [
            self.effects([*c.cost, *(a.effect for a in c.abilities)])
            for c in spec.rules.cards
        ]
        for key, plan in hints["plans"].items():
            ranks = np.zeros(len(spec.hexes), dtype=np.float32)
            for rank, h in enumerate(reversed(plan["route"]), 1):
                ranks[spec.hexes[h]] = rank
            self.routes[key] = ranks

    def effects(self, effects):
        r = len(self.spec.rules.resources)
        counts = np.zeros(2 * r + len(self.spec.rules.tracks) + 8, np.float32)
        ops = (
            "points",
            "diamond",
            "draw",
            "place_terrain",
            "place_road",
            "build",
            "rabbit",
            "industry",
        )
        pending = list(effects)
        while pending:
            e = pending.pop()
            if e.op in ("gain", "pay", "gain_income"):
                for key, amount in e.res.items():
                    i = self.spec.index["resources"][key] + r * (e.op == "gain_income")
                    counts[i] += (amount if isinstance(amount, int) else 1) * (
                        -1 if e.op == "pay" else 1
                    )
            elif e.op == "track":
                counts[2 * r + self.spec.index["tracks"][e.track]] += (
                    e.steps if isinstance(e.steps, int) else 1
                )
            elif e.op in ops:
                q = next((getattr(e, k) for k in ("n", "q", "max") if hasattr(e, k)), 1)
                counts[ops.index(e.op) - len(ops)] += q if isinstance(q, int) else 1
            elif e.op == "seq":
                pending.extend(e.effects)
            elif e.op == "choice":
                pending.extend(e.options)
            elif e.op == "repeat":
                pending.append(e.effect)
        return counts

    def action_inputs(self, game, actions):
        s, spec = game.state, self.spec
        f = s.stack[-1]
        facts = np.zeros(
            (
                len(actions),
                6 + 2 * len(spec.rules.resources) + len(spec.rules.tracks) + 8,
            ),
            np.float32,
        )
        groups = (
            list(game.components(np.flatnonzero(s.buildings[0] >= 0)))
            if f.kind == "BUILD"
            else []
        )
        for row, a in zip(facts, actions, strict=True):
            kind, *args = game.layout.decode(a)
            if kind == "build":
                b = spec.index["buildings"][args[0]]
                h = spec.hexes[args[1]]
                touching = [group for group in groups if group & spec.neighbors[h]]
                kinds = [{s.buildings[0, k] for k in g} for g in touching]
                row[:5] = [
                    int((s.buildings[0] == b).sum()),
                    len(touching),
                    len({b}.union(*kinds)),
                    sum(len(k) >= spec.settings.city_kinds for k in kinds),
                    h in spec.capitals,
                ]
            elif kind == "road":
                edge = spec.edges[args[0]]
                cells = list(spec.edge_cells[edge])
                row[:3] = [
                    sum(s.terrain[0, h] >= 0 and not s.flipped[h] for h in cells),
                    sum(
                        edge in edges and not s.active_zones[i]
                        for i, (_, edges) in enumerate(spec.draw_zones)
                    ),
                    sum(s.roads[0, e] for e in spec.edge_neighbors[edge]),
                ]
            elif kind in ("card", "discard") or (
                kind == "procedure" and args[0] in ("search", "from_hand")
            ):
                row[6:] = self.card_ops[spec.index["cards"][args[-1]]]
            elif kind in ("choice", "pay_choice"):
                row[6:] = self.effects([dict(f.params)[int(args[0])]])
            elif kind == "space" or (kind == "procedure" and args[0] == "disc"):
                area, slot = spec.slots[spec.slot_index[tuple(args[-2:])]]
                row[6:] = self.effects(
                    [*area.cost, *slot.cost, *area.rewards, *slot.rewards]
                )
            elif kind == "track":
                t = game.rules.tracks[spec.index["tracks"][args[0]]]
                pos = game.position(t.id)
                row[:3] = [
                    pos,
                    sum(b <= pos for b in t.bands or []),
                    min((b - pos for b in t.bands or [] if b > pos), default=0),
                ]
        return facts

    def __call__(self, game):
        row = super().__call__(game)
        row["action_facts"] = self.action_inputs(game, row["actions"])
        s, spec = game.state, self.spec
        ch = game.rules.characters[s.characters[0]].id
        plan_id = self.hints["fixed"][ch]
        plan = self.hints["plans"][plan_id]
        stage = plan["rounds"][s.round - 1]
        ranks = self.routes[plan_id]
        terrain, built = s.terrain[0] >= 0, s.buildings[0] >= 0
        open_sites = (spec.capital_mask | s.flipped) & ~built
        row["cells"] = np.column_stack((row["cells"], ranks, self.distances))
        one_hot = [float(k == plan_id) for k in self.hints["plans"]]
        route_count = (terrain & (ranks > 0)).sum()
        row["vector"] = np.concatenate(
            (
                row["vector"],
                one_hot,
                [
                    terrain.sum(),
                    route_count,
                    stage["land"] - route_count,
                    built.sum(),
                    stage.get("build_target", 0) - built.sum(),
                    open_sites.sum(),
                    s.rabbits[0].sum(),
                    s.roads[0].sum(),
                    s.hand[0].sum(),
                    s.flipped.sum(),
                    stage["income"],
                    stage["progress"],
                    stage["advance"],
                ],
                self.distances[terrain | spec.capital_mask].min(axis=0),
            ),
            dtype=np.float32,
        )
        return row


def plan_hints(config):
    return {
        "fixed": config["fixed"],
        "plans": {
            k: {
                "route": v["route"],
                "rounds": [
                    {
                        key: stage[key]
                        for key in (
                            "land",
                            "income",
                            "progress",
                            "advance",
                            "build_target",
                        )
                        if key in stage
                    }
                    for stage in v["rounds"]
                ],
            }
            for k, v in config["plans"].items()
        },
    }
