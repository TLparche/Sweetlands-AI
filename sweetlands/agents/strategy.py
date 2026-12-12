import json
from pathlib import Path

import numpy as np


class StrategyAgent:
    def __init__(self, seed, config):
        self.profile = (
            json.loads(Path(config).read_bytes())
            if isinstance(config, (str, Path))
            else config
        )

    def decision(self, game):
        return _Decision(game, self.profile)

    def select_game_action(self, game):
        actions = game.legal_actions()
        if len(actions) == 1:
            return actions[0]
        decision = self.decision(game)
        return max(actions, key=lambda a: decision.priority(game.layout.decode(a)))

    def ranked_actions(self, game):
        actions = game.legal_actions()
        if len(actions) < 2:
            return actions
        decision = self.decision(game)
        return sorted(
            actions,
            key=lambda a: decision.priority(game.layout.decode(a)),
            reverse=True,
        )


class _Decision:
    def __init__(self, game, profile):
        self.g, self.s, self.spec = game, game.state, game.spec
        self.p = profile
        self.frame = self.s.stack[-1] if self.s.stack else None
        self.round = self.s.round
        self.left = game.rules.rounds.count - self.round
        self.ch = game.rules.characters[self.s.characters[0]].id
        self.stage = profile["rounds"][self.round - 1]
        self.character = profile["characters"][self.ch]
        self.route = profile["route"]
        self.terrain = self.s.terrain[0]
        self.built = self.s.buildings[0]
        self.route_count = sum(
            self.terrain[self.spec.hexes[h]] >= 0 for h in self.route
        )
        self.open_sites = (self.s.flipped | self.spec.capital_mask) & (self.built < 0)
        self.animals = int(self.s.rabbits[0].sum())
        self.food = self.g.position(self.spec.settings.food)
        self.next_food = next(
            (r.position for r in self.spec.settings.rabbits[self.animals :]), self.food
        )
        self.hand = (
            int(self.s.hand.sum()) - game.rules.rounds.hand_floor[self.round - 1]
        )
        self.w = profile["weights"]
        self.purchase = None
        self.reserve = sum(
            self.s.tracks[0, i] == self.spec.track_limit[i] - 1
            for i, t in enumerate(game.rules.tracks)
            if t.bands
        )

    def priority(self, key):
        kind, *args = key
        if self.frame.kind == "TURN":
            return self.turn(kind, args)
        if kind == "terrain":
            h = self.spec.hexes[args[0]]
            rank = (
                self.route.index(args[0]) if args[0] in self.route else len(self.route)
            )
            return (
                (len(self.route) - rank) * self.w["route"]
                + sum(self.s.roads[0, e] for e in self.spec.incident[h])
                + 1
            )
        if kind == "road":
            e = self.spec.edges[args[0]]
            cells = self.spec.edge_cells[e]
            flip = sum(self.terrain[h] >= 0 and not self.s.flipped[h] for h in cells)
            along = sum(self.spec.topology.cells[h][0] in self.route for h in cells)
            proximity = sum(
                1 / (1 + rank)
                for rank, cell in enumerate(self.route)
                if self.spec.hexes[cell] in cells
                and not self.s.flipped[self.spec.hexes[cell]]
            )
            draw = sum(
                e in edges and not self.s.active_zones[i]
                for i, (_, edges) in enumerate(self.spec.draw_zones)
            )
            return (
                1
                + flip * self.w["flip"]
                + along
                + draw * self.w["draw_zone"]
                + proximity * self.w["route"]
            )
        if kind == "build":
            return self.build(*args)
        if kind in ("choice", "pay_choice"):
            return self.effect(dict(self.frame.params)[int(args[0])])
        if kind == "track":
            return self.track(args[0])
        if kind == "discard":
            return -self.card(args[0])
        if kind == "procedure":
            return self.procedure(*args)
        if kind == "stop":
            return -self.w["stop"]
        return 1.0

    def stock(self, resource):
        return self.s.resources[0, self.spec.index["resources"][resource]]

    def resource_value(self, resource, income):
        i = self.spec.index["resources"][resource]
        if income:
            factor = (
                1
                if self.character.get("equal_income")
                and resource != self.spec.settings.money
                else self.p["resource_weights"][resource]
            )
            return (
                self.stage["income"]
                * factor
                / (1 + self.s.income[0, i] / self.w["saturation"])
            )
        need = self.p["stock_targets"][resource]
        return self.p["resource_weights"][resource] * (
            1 + max(0, need - self.stock(resource)) / max(1, need)
        )

    def track(self, key):
        i = self.spec.index["tracks"][key]
        t = self.g.rules.tracks[i]
        pos = self.g.position(key)
        if key == self.spec.settings.food:
            return self.w["axis"] if pos < self.next_food else 1.0
        if not t.bands:
            return self.w["axis"] * self.character.get("industry", 0.5)
        bands = [n for n in t.bands if n > pos]
        if not bands:
            return 0.0
        selector, ratios = self.p["tracks"][key]
        rule = self.g.rules.selectors[self.spec.index["selectors"][selector]]
        count = self.g.procedure.count(self.g, 0, rule)
        band = len(t.bands) - len(bands)
        extent = count + self.left * self.p["track_growth"][key]
        value = (ratios[band + 1] - ratios[band]) * extent / (bands[0] - pos)
        if self.character.get("balance"):
            total = sum(
                self.g.position(o.id) for o in self.g.rules.tracks if o.group == t.group
            )
            value += self.w["balance"] / (1 + total)
        return self.stage["progress"] * (value + (self.w["unlock"] if band == 0 else 0))

    def effect(self, e):
        op = e.op
        if op in ("gain_income", "gain", "pay"):
            value = sum(
                self.resource_value(k, op == "gain_income") * self.g.amount(0, q)
                for k, q in e.res.items()
            )
            return -value if op == "pay" else value
        if op == "convert":
            value = (
                self.resource_value(e.to, False) * e.rate[1]
                - self.resource_value(e.from_, False) * e.rate[0]
            )
            if e.from_ == self.spec.settings.money and e.to == self.purchase_plan()[1]:
                value += self.w["urgent"]
            return value
        if op == "track":
            return self.track(e.track) * self.g.amount(0, e.steps)
        if op == "points":
            return self.g.quantity(0, e.q) * self.p["point_weights"].get(e.kind, 1)
        if op == "diamond":
            return self.g.quantity(0, e.q) * self.w["diamond"]
        if op == "seq":
            return sum(self.effect(item) for item in e.effects)
        if op == "choice":
            return max(map(self.effect, e.options), default=0)
        if op == "repeat":
            return self.g._repetitions(0, e) * self.effect(e.effect)
        if op == "if":
            branch = e.then if self.g.condition(0, e.cond) else e.else_
            return self.effect(branch) if branch is not None else 0
        if op == "allocate_steps":
            return self.g.amount(0, e.steps) * max(
                (
                    self.track(t)
                    for t in e.tracks
                    if not e.group
                    or self.g.rules.tracks[self.spec.index["tracks"][t]].group
                    == e.group
                ),
                default=0,
            )
        if op in ("place_terrain", "place_road"):
            return e.max * self.p["effects"][op]
        return self.p["effects"].get(op, 1)

    def card(self, key):
        i = self.spec.index["cards"][key]
        c = self.g.rules.cards[i]
        immediate = sum(
            self.effect(a.effect) for a in c.abilities if a.trigger == "immediate"
        )
        ongoing = sum(
            self.effect(a.effect)
            for a in c.abilities
            if a.trigger in ("pass", "income", "on:industry_bonus")
        )
        cost = sum(self.effect(e) for e in self.g._price(i))
        return (
            immediate
            + (1 + self.left) * ongoing * self.w["ongoing"]
            + cost * self.w["price"]
        )

    def build(self, key, cell):
        b, h = self.spec.index["buildings"][key], self.spec.hexes[cell]
        count = int(np.count_nonzero(self.built == b))
        g = self.g
        adjacent = self.spec.neighbors[h]
        groups = [
            group
            for group in g.components(np.flatnonzero(self.built >= 0))
            if not adjacent.isdisjoint(group)
        ]
        kinds = [{self.built[n] for n in group} for group in groups]
        joined = {b}.union(*kinds)
        threshold = self.spec.settings.city_kinds
        cities = int(len(joined) >= threshold) - sum(len(k) >= threshold for k in kinds)
        value = cities * self.w["city"] + min(len(joined), threshold)
        if (
            self.round == 1
            and h in self.spec.capitals
            and key == self.character["opening"]
        ):
            value += self.w["opening"]
        if key == self.character.get("gate") and count == 0:
            value += self.w["gate"]
        row = self.spec.rows[self.s.boards[0]][key]
        slots = g.available_slots(row)
        if slots:
            value += (
                max(sum(self.effect(e) for e in slot.rewards) for slot in slots)
                * self.w["row_bonus"]
            )
            if key in self.p["completion_rows"] and count > 0:
                value += self.w["completion"] / (
                    (1 + self.left) * max(1, len(row.slots) - count) ** 2
                )
        return value + 1

    def procedure(self, name, *args):
        value = args[-1] if args else None
        if name == "tech":
            order = self.p["tech_order"]
            return len(order) - order.index(value) if value in order else 0
        if name == "face":
            return self.stage.get("faces", {}).get(value, 0) + sum(
                self.effect(e) for e in self.spec.settings.faces[int(value)].rewards
            )
        if name == "support":
            slot = int(value)
            groups = self.spec.settings.support
            offset = sum(map(len, groups[:slot]))
            ids = self.s.support_board[offset : offset + len(groups[slot])]
            section = self.g.rules.support_tiles
            return sum(
                self.stage["support"].get(section[i].id, 0)
                + self.character.get("support", {}).get(section[i].id, 0)
                + sum(
                    self.effect(a.effect)
                    for a in section[i].abilities
                    if a.trigger == "pass"
                )
                for i in ids
            )
        if name in ("search", "from_hand"):
            return self.card(value)
        if name == "row":
            row = self.spec.rows[self.s.boards[0]][self.frame.params[1]]
            slot = next(r for r in row.slots if r.id == value)
            return sum(self.effect(e) for e in slot.rewards)
        if name == "install":
            return (
                1
                if self.s.diamonds[0] > self.reserve
                and (self.left >= 2 or self.stage["install"])
                else -1
            )
        if name == "mixed":
            return self.w["route"] if value == "terrain" else 1
        if name == "group":
            return max(
                (self.track(t.id) for t in self.g.rules.tracks if t.group == value),
                default=0,
            )
        if name == "decline":
            return 0
        return 1

    def turn(self, kind, args):
        if kind == "procedure" and args[0] == "flip":
            return self.w["urgent"]
        if kind == "pass":
            return 0
        if kind == "card":
            return self.w["card"] + self.character.get("cards", 0) + self.card(args[0])
        if kind == "convert":
            return self.conversion(args[0])
        if kind == "space" or (kind == "procedure" and args[0] == "disc"):
            space, slot = args[-2:]
            row = self.g.rules.spaces[self.spec.index["spaces"][space]]
            index = next(i for i, t in enumerate(row.slots) if t.id == slot)
            fee = 0 if kind == "procedure" else (index + 1) * self.w["slot_cost"]
            return self.space(self.p["spaces"].get(space), index) - fee
        return -self.w["stop"]

    def space(self, action, index):
        w, stage = self.w, self.stage
        need = self.route_count < stage["land"]
        if action in ("build", "multi_build"):
            if (
                self.round == 1
                and not np.any(self.s.tech_tiles[0])
                and np.any(self.open_sites & self.spec.capital_mask)
            ):
                return w["opening"]
            return (
                w["build"] + w["multi"] * (action == "multi_build")
                if self.open_sites.sum() >= 2
                else w["build_one"]
            )
        if action in ("expand", "mixed"):
            return (w["expand"] if need else w["expand_extra"]) + (
                w["mixed"] if action == "mixed" else 0
            )
        if action == "roads":
            return (
                w["roads"]
                if (self.terrain[~self.s.flipped] >= 0).sum() >= 2
                else w["road_extra"]
            )
        if action in ("food", "multi_food"):
            if self.opening_axis() and self.animals == 0:
                return (
                    w["opening_axis"] if self.food < self.next_food else w["extra_food"]
                )
            return (w["food"] if self.food < self.next_food else w["extra_food"]) + w[
                "multi"
            ] * (action == "multi_food")
        if action in ("animal", "multi_animal"):
            if self.animals >= len(self.spec.settings.rabbits):
                return w["extra_food"]
            if self.opening_axis() and self.animals == 0:
                return w["opening_axis"]
            return w["animal"] + w["multi"] * (action == "multi_animal")
        if action in ("industry", "multi_industry"):
            factor = (
                self.character.get("industry", 0.5)
                if not self.g.industry_icons()
                else 1
            )
            return factor * w["industry"] + w["multi"] * (action == "multi_industry")
        if action == "progress":
            return stage["advance"] if self.s.diamonds[0] > self.reserve else w["save"]
        return w.get(action, 0)

    def opening_axis(self):
        if self.round != 1:
            return False
        for key in self.p["opening_spaces"]:
            space = self.g.rules.spaces[self.spec.index["spaces"][key]]
            first = self.spec.slot_index[(key, space.slots[0].id)]
            if self.s.occupancy[first] not in (-1, 0):
                return False
        return True

    def open_purchases(self, actions):
        for space in self.g.rules.spaces:
            if (space.opens_round or 1) > self.round or space.id not in self.p[
                "spaces"
            ]:
                continue
            action = self.p["spaces"][space.id]
            if action not in actions:
                continue
            for i, slot in enumerate(space.slots):
                if self.s.occupancy[self.spec.slot_index[space.id, slot.id]] == -1:
                    break
            else:
                continue
            if not self.s.discs[0] and any(
                e.op == "discard" and self.hand < self.g.amount(0, e.n)
                for e in slot.cost
            ):
                continue
            yield space, action, i, slot

    def purchase_value(self, action, slot_index, shortage):
        value = self.space(action, slot_index) - shortage * self.w["buy_penalty"]
        if not self.s.discs[0]:
            value -= (slot_index + 1) * self.w["slot_cost"]
        return value

    def purchase_plan(self):
        if self.purchase is not None:
            return self.purchase
        funds = self.stock(self.spec.settings.money)
        price = self.p["purchase_price"]
        best = (-self.w["stop"], None)
        for space, action, i, _ in self.open_purchases(self.p["purchasable"]):
            if not self.g._space_possible(space):
                continue
            gaps = {}
            for e in self.g.area_cost(space):
                if e.op == "pay":
                    for resource, q in e.res.items():
                        gaps[resource] = max(
                            0, self.g.amount(0, q) - self.stock(resource)
                        )
            shortage = sum(gaps.values())
            if not shortage or price * shortage > funds:
                continue
            value = self.purchase_value(action, i, shortage)
            if value > best[0]:
                best = value, max(gaps, key=gaps.get)
        self.purchase = best
        return best

    def conversion(self, key):
        action = self.p["conversions"].get(key)
        if action == "free_build":
            return self.w["urgent"] + 1
        if action == "sell":
            return self.w["finish"] if self.left == 0 and self.hand == 0 else -1
        if action == "buy":
            return self.purchase_plan()[0]
        if action == "place":
            return (
                self.w["free_place"]
                if self.route_count < self.stage["land"]
                else self.w["extra_place"]
            )
        if action == "discard":
            return self.w["trade_card"] if self.hand else -1
        return -1
