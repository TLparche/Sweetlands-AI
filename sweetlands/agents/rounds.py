import json
from collections import Counter
from copy import copy
from functools import cached_property, lru_cache
from pathlib import Path
from time import perf_counter

import numpy as np

from sweetlands.engine import CHANCE

from .portfolio import (
    PlanAgent,
    _distances,
    _PlanDecision,
    goal_distances,
    remaining_distances,
)
from .simulation import public_clone


@lru_cache(maxsize=16)
def _zone_edges(spec):
    return _distances(spec.edge_neighbors, (edges for _, edges in spec.draw_zones))


def _zone_gaps(game):
    s, spec = game.state, game.spec
    land = remaining_distances(game)[len(spec.ports) :]
    edges = _zone_edges(spec)
    road = np.full(len(edges), len(spec.edges), dtype=int)
    if spec.start_edges:
        road = 1 + edges[:, list(spec.start_edges)].min(axis=1)
    if s.roads[0].any():
        road = np.minimum(road, edges[:, s.roads[0]].min(axis=1))
    return land, road


class _RoundDecision(_PlanDecision):
    @cached_property
    def zone_steps(self):
        land, road = _zone_gaps(self.g)
        pending = ~self.s.active_zones
        land, road = land[pending], road[pending]
        nearest = (land + road).min()
        cells = goal_distances(self.spec)[len(self.spec.ports) :][pending]
        edges = _zone_edges(self.spec)[pending]
        return (
            nearest - (np.minimum(land[:, None], cells) + road[:, None]).min(axis=0),
            nearest - (np.minimum(road[:, None], edges) + land[:, None]).min(axis=0),
        )

    def priority(self, key):
        value = super().priority(key)
        if (
            self.stage.get("zone_step")
            and key[0] in ("terrain", "road")
            and self.s.active_zones.sum()
            < min(len(self.spec.draw_zones), self.stage["zone_target"])
        ):
            if key[0] == "terrain":
                value += (
                    self.stage["zone_step"]
                    * self.zone_steps[0][self.spec.hexes[key[1]]]
                )
            else:
                value += (
                    self.stage["zone_step"]
                    * self.zone_steps[1][self.spec.edges[key[1]]]
                )
        if not self.stage.get("flip_value"):
            return value
        if key[0] == "terrain":
            site = self.spec.hexes[key[1]]
            if any(self.s.roads[0, edge] for edge in self.spec.incident[site]):
                value += self.stage["flip_value"] * self.face_values[key[2]]
        elif key[0] == "road":
            edge = self.spec.edges[key[1]]
            for site in self.spec.edge_cells[edge]:
                if self.terrain[site] >= 0 and not self.s.flipped[site]:
                    value += self.stage["flip_value"] * sum(
                        self.effect(e) for e in self.g._face_rewards(site)
                    )
        return value

    def resource_value(self, resource, income):
        if income and not self.stage["income"]:
            return 0
        if income and "income_prices" in self.p:
            i = self.spec.index["resources"][resource]
            return (
                self.left
                * self.stage["income"]
                * self.p["income_prices"][resource]
                / (1 + self.s.income[0, i] / self.w["saturation"])
            )
        return super().resource_value(resource, income)

    def effect(self, e):
        if e.op == "pay_income":
            return -sum(
                self.resource_value(r, True) * self.g.amount(0, n)
                for r, n in e.res.items()
            )
        if e.op in ("build", "build_on"):
            return e.max * self.p["effects"].get(e.op, 1)
        if e.op == "optional_repeat":
            if not self.g.can_pay(0, e.cost) or not self.can_spend_diamonds(e.cost):
                return 0
            gain = self.effect(e.effect) + sum(self.effect(c) for c in e.cost)
            return max(0, gain) * self.g.amount(0, e.max)
        value = super().effect(e)
        if e.op == "repeat" and value > 0 and not isinstance(e.times, int):
            return value * self.w["repeat"]
        return value

    def card(self, key):
        card = self.g.rules.cards[self.spec.index["cards"][key]]
        value = super().card(key)
        if "income_prices" in self.p:
            receipts = self.left if self.stage["income"] else 0
            excess = (1 + self.left - receipts) * self.w["ongoing"]
            if not receipts and "income" in self.stage["triggers"]:
                excess += self.stage["card_bonus"]
            value -= excess * sum(
                self.effect(a.effect) for a in card.abilities if a.trigger == "income"
            )
        stars = self.p["card_stars"].get(key)
        if stars is not None:
            value += (stars[self.round - 1] - self.w["neutral_star"]) * self.w["star"]
        if any(a.trigger == "pass" for a in card.abilities):
            value += self.stage["pass_card"]
        return value

    @cached_property
    def hand_action_value(self):
        if self.s.discs[0] and self.g.rules.rounds.personal_disc_waives_hand_cost:
            return 0.0
        best = 0.0
        for kind, *args in self.g._turn_options(0):
            if kind != "space":
                continue
            _, slot = self.spec.slots[self.spec.slot_index[tuple(args)]]
            cost = sum(
                self.g.amount(0, e.n)
                for e in slot.cost
                if e.op == "discard" and not e.up_to
            )
            if cost:
                spare = max(0, self.hand - cost)
                best = max(best, super().turn(kind, args) / (cost * (1 + spare)))
        return best

    def turn(self, kind, args):
        if kind == "card" and "hand_price" in self.w:
            net = self.card(args[0]) - self.w["hand_price"] * self.hand_action_value
            if net < self.w["minimum_play"]:
                return -float("inf")
            return net
        return super().turn(kind, args)

    @cached_property
    def diamond_reserve(self):
        unfinished = sum(
            self.g.position(key) < self.spec.track_limit[self.spec.index["tracks"][key]]
            for key in self.character["finish_tracks"]
        )
        return max(self.reserve, min(unfinished, self.stage["reserve"]))

    def can_spend_diamonds(self, costs):
        spent = -sum(self.g.quantity(0, e.q) for e in costs if e.op == "diamond")
        return spent <= 0 or self.s.diamonds[0] - spent >= self.diamond_reserve

    def procedure(self, name, *args):
        if name == "install":
            card, free = self.frame.params[1:]
            price = (
                0
                if free
                else max(
                    0,
                    self.spec.settings.install_price
                    + self.g.modifier(0, "automate.diamond_cost"),
                )
            )
            if price and self.s.diamonds[0] - price < self.diamond_reserve:
                return -float("inf")
            color = self.spec.settings.columns[args[-1]]
            value = self.p["install_colors"][color]
            return value + sum(
                self.effect(a.effect)
                for a in self.g.rules.cards[card].abilities
                if a.trigger == "on:industry_bonus"
            )
        if name == "support":
            groups = self.spec.settings.support
            slot = int(args[-1])
            offset = sum(map(len, groups[:slot]))
            score = 0
            for i in self.s.support_board[offset : offset + len(groups[slot])]:
                tile = self.g.rules.support_tiles[i]
                if tile.id == self.p["discount_tile"]:
                    score += self.w["discount_tile"]
                score += self.stage["support"].get(tile.id, 0)
                if self.round >= self.character["pass_support_round"]:
                    score += sum(
                        self.effect(a.effect)
                        for a in tile.abilities
                        if a.trigger == "pass"
                    )
            return score
        if name == "accept" and self.frame.params[0] == "repeat":
            effect = self.frame.params[1]
            if not self.can_spend_diamonds(effect.cost):
                return -float("inf")
            return self.effect(effect.effect) + sum(self.effect(c) for c in effect.cost)
        return super().procedure(name, *args)

    def build(self, key, cell):
        site = self.spec.hexes[cell]
        value = super().build(key, cell) + self.stage.get("build_bonus", {}).get(key, 0)
        if self.w.get("site_reward"):
            value += self.w["site_reward"] * sum(
                self.effect(e) for e in self.g._face_rewards(site)
            )
        if site in self.settled_neighbors:
            value -= self.w.get("separate_city", 0)
        return value

    @cached_property
    def settled_neighbors(self):
        if not self.w.get("separate_city"):
            return set()
        return {
            n
            for group in self.g.components(np.flatnonzero(self.built >= 0))
            if len({self.built[h] for h in group}) >= self.spec.settings.city_kinds
            for h in group
            for n in self.spec.neighbors[h]
        }

    def track(self, key):
        value = super().track(key)
        goals = self.character["goals"]
        target = goals[self.round - 1].get("track:" + key, 0)
        if self.g.position(key) < target:
            value += self.stage.get("track_deficit", 0)
        if self.stage.get("track_outlook") and key in self.p["tracks"]:
            selector, ratios = self.p["tracks"][key]
            band = self.g.rules.tracks[self.spec.index["tracks"][key]].bands
            pos = self.g.position(key)
            current = sum(n <= pos for n in band)
            rule = self.g.rules.selectors[self.spec.index["selectors"][selector]]
            count = self.g.procedure.count(self.g, 0, rule)
            projected = max(count, goals[-1].get(selector, count))
            gain = max(
                (
                    (ratios[j] - ratios[current]) / (n - pos)
                    for j, n in enumerate(band, 1)
                    if n > pos
                ),
                default=0,
            )
            value += self.stage["track_outlook"] * projected * gain
        return value

    def space(self, action, index):
        if action == "progress":
            if not self.stage["allow_progress"] or self.s.diamonds[0] < (
                self.diamond_reserve + self.p["progress_price"]
            ):
                return -float("inf")
            if any(
                any(self.g.install_groups(i, False))
                for i in np.flatnonzero(self.s.hand[0])
            ):
                return -float("inf")
        score = super().space(action, index)
        if index and action in self.stage["key_spaces"]:
            score += index * self.w["slot_cost"]
        return score


class RoundPolicy(PlanAgent):
    def decision(self, game):
        return _RoundDecision(game, self.profile)

    def cash_demand(self, game, round_number):
        decision = self.decision(game)
        decision.round = round_number + 1
        decision.left = game.rules.rounds.count - decision.round
        decision.stage = self.profile["rounds"][round_number]
        money = game.spec.settings.money

        def price(cost):
            return sum(
                game.amount(0, e.res[money])
                for e in cost
                if e.op == "pay" and money in e.res
            )

        best = (0.0, 0)
        for i in np.flatnonzero(game.state.hand[0]):
            key = game.rules.cards[i].id
            cost = price(game._price(i))
            if cost:
                net = decision.card(key)
                if net > self.profile["weights"]["minimum_play"] and net > best[0]:
                    best = net, cost
        fees = max(
            (
                price(game.area_cost(space))
                for space in game.rules.spaces
                if self.profile["spaces"].get(space.id) in decision.stage["key_spaces"]
                and (space.opens_round or 1) <= decision.round
            ),
            default=0,
        )
        shortages = 0
        for r in self.profile["basics"]:
            i = game.spec.index["resources"][r]
            projected = game.state.resources[0, i] + game.state.income[0, i]
            shortages += max(0, self.profile["stock_targets"][r] - projected)
        return best[1] + fees + shortages * self.profile["purchase_price"]

    def round_value(self, game, round_number):
        score = float(game.scores()[0])
        if round_number == game.rules.rounds.count:
            return score
        s, spec = game.state, game.spec
        stage = self.profile["rounds"][round_number - 1]
        ch = self.profile["characters"][game.rules.characters[s.characters[0]].id]
        current = ch["goals"][round_number - 1]
        following = ch["goals"][round_number]
        weights = self.profile["goal_weights"]
        money = spec.settings.money
        future_income = game.rules.rounds.count - round_number
        demand = (
            self.cash_demand(game, round_number)
            if "income_prices" in self.profile
            else None
        )
        cash = s.resources[0, spec.index["resources"][money]]
        result = stage["score_weight"] * score
        if stage.get("zone_ready") and spec.draw_zones:
            land, road = _zone_gaps(game)
            result -= (
                stage["zone_ready"] * np.sort(land + road)[: stage["zone_target"]].sum()
            )
        for key in dict.fromkeys((*current, *following)):
            kind, _, item = key.partition(":")
            if kind == "building":
                count = np.count_nonzero(
                    s.buildings[0] == spec.index["buildings"][item]
                )
            elif kind == "track":
                count = game.position(item)
            elif kind == "tech":
                count = s.tech_tiles[0, spec.index["tech_tiles"][item]]
            elif kind == "capital_buildings":
                count = np.count_nonzero(s.buildings[0, spec.capital_mask] >= 0)
            elif kind == "capital_roads":
                count = sum(s.roads[0, e] for e in spec.start_edges)
            elif kind == "capital_flips":
                adjacent = (
                    set().union(*(spec.neighbors[h] for h in spec.capitals))
                    - spec.capitals
                )
                count = sum(s.flipped[h] for h in adjacent)
            elif kind == "minimum_income":
                count = min(
                    s.income[0, spec.index["resources"][r]]
                    for r in self.profile["basics"]
                )
            else:
                sel = game.rules.selectors[spec.index["selectors"][key]]
                count = game.procedure.count(game, 0, sel)
            if demand is not None and key == "income_" + money:
                count = min(count, max(0, demand - cash) / future_income)
            attained = min(count, current.get(key, 0))
            preparation = max(0, min(count, following.get(key, 0)) - attained)
            weight = weights[key]
            if key.startswith("income_") or key == "minimum_income":
                weight *= stage["income_weight"]
                if demand is not None:
                    weight *= future_income
            result += weight * (attained + stage["next_weight"] * preparation)
        sites = np.count_nonzero((s.flipped | spec.capital_mask) & (s.buildings[0] < 0))
        available = min(sites, stage["site_cap"]) * stage["site_value"]
        hand = (
            s.hand[0].sum()
            + game.rules.rounds.draw[round_number]
            + s.active_zones.sum()
        )
        available += min(hand, stage["hand_cap"]) * stage["hand_value"]
        for r, cap in self.profile["stock_targets"].items():
            i = spec.index["resources"][r]
            amount = s.resources[0, i] + s.income[0, i]
            if demand is not None and r == money:
                cap, amount = demand, cash
            available += min(cap, amount) * self.profile["resource_weights"][r]
        return result + stage["stock_weight"] * available


class _UntilReset:
    def __init__(self, procedure):
        self.procedure = procedure

    def __getattr__(self, name):
        return getattr(self.procedure, name)

    def advance(self, game, key, player):
        if key != ("reset",):
            self.procedure.advance(game, key, player)


class RoundPlanner:
    def __init__(self, seed, config, *, seconds=None):
        self.config = (
            json.loads(Path(config).read_bytes())
            if isinstance(config, (str, Path))
            else config
        )
        limits = self.config["search"]
        self.seconds = limits["seconds"] if seconds is None else seconds
        self.turn_seconds = limits.get("turn_seconds")
        if self.turn_seconds is not None and seconds is not None:
            self.turn_seconds = seconds
            self.seconds = min(seconds, limits["seconds"])
        self.samples = limits["samples"]
        self.turn_samples = limits.get("turn_samples")
        self.branches = limits.get("branches", 0)
        self.distinct_final_builds = limits.get("distinct_final_builds", False)
        self.widths = {"TURN": limits["candidates"], **limits.get("frames", {})}
        if (
            not np.isfinite(self.seconds)
            or self.seconds <= 0
            or (
                self.turn_seconds is not None
                and (not np.isfinite(self.turn_seconds) or self.turn_seconds <= 0)
            )
            or (
                self.turn_samples is not None
                and (not isinstance(self.turn_samples, int) or self.turn_samples < 1)
            )
            or not isinstance(self.samples, int)
            or not isinstance(self.branches, int)
            or self.branches < 0
            or any(not isinstance(width, int) for width in self.widths.values())
            or min(self.widths.values()) < 2
            or self.samples < 1
        ):
            raise ValueError("invalid round search limits")
        self.rng = np.random.default_rng(seed)
        self.deadline = None
        self.plan_id = None
        self.stats = Counter()
        self.plans = {k: RoundPolicy(seed, v) for k, v in self.config["plans"].items()}

    def policy(self, game):
        character = game.rules.characters[game.state.characters[0]].id
        self.plan_id = self.config["fixed"][character]
        return self.plans[self.plan_id]

    def for_sample(self, seed, deadline):
        sampled = copy(self)
        if seed is not None:
            sampled.rng = np.random.default_rng(seed)
        sampled.deadline = deadline
        return sampled

    def _sample(self, game, policy, action, seed, deadline, branch=False):
        child = public_clone(game)
        if game.state.round < game.rules.rounds.count:
            child.procedure = _UntilReset(child.procedure)
        child.state.rng.bit_generator.state = np.random.PCG64(seed).state
        child.apply(action)
        while not child.is_terminal():
            if perf_counter() >= deadline:
                return None
            if child.current_actor == CHANCE:
                child.sample_chance()
            else:
                if branch and child.state.stack[-1].kind == "TURN":
                    ranked = policy.ranked_actions(child)
                    action = ranked[0]
                    if len(ranked) > 1:
                        key = child.layout.decode(ranked[1])
                        if np.isfinite(policy.decision(child).priority(key)):
                            action = ranked[1]
                            branch = False
                            self.stats["alternative_turns"] += 1
                else:
                    action = policy.select_game_action(child)
                child.apply(action)
        return policy.round_value(child, game.state.round)

    def ranked_actions(self, game):
        policy = self.policy(game)
        frame = game.state.stack[-1].kind
        width = self.widths.get(frame)
        if width is None:
            return policy.ranked_actions(game)
        seconds = (
            self.turn_seconds
            if frame == "TURN" and self.turn_seconds is not None
            else self.seconds
        )
        samples = (
            self.turn_samples
            if frame == "TURN" and self.turn_samples is not None
            else self.samples
        )
        deadline = perf_counter() + seconds
        if self.deadline is not None:
            deadline = min(deadline, self.deadline)
        decision = policy.decision(game)
        priorities = {
            a: decision.priority(game.layout.decode(a)) for a in game.legal_actions()
        }
        ranked = sorted(
            (a for a in priorities if np.isfinite(priorities[a])),
            key=priorities.get,
            reverse=True,
        )
        active = ranked[:width]
        if (
            self.distinct_final_builds
            and game.state.stack[-1].kind == "BUILD"
            and game.state.round == game.rules.rounds.count
        ):
            first = {}
            for a in ranked:
                key = game.layout.decode(a)
                group = key[:2] if key[0] == "build" else key[:1]
                first.setdefault(group, a)
            active = list(dict.fromkeys([*first.values(), *active]))[:width]
        if len(active) < 2:
            return ranked
        totals = dict.fromkeys(active, 0.0)
        self.stats["roots"] += 1
        for sample in range(samples):
            seed = self.rng.integers(2**63 - 1)
            values = {}
            for a in active:
                value = self._sample(game, policy, a, seed, deadline)
                if value is None:
                    break
                values[a] = value
            self.stats["round_samples"] += len(values)
            if (
                self.branches
                and game.state.stack[-1].kind == "TURN"
                and len(values) == len(active)
            ):
                for a in sorted(values, key=values.get, reverse=True)[: self.branches]:
                    alternative = self._sample(
                        game, policy, a, seed, deadline, branch=True
                    )
                    if alternative is None:
                        break
                    self.stats["second_branches"] += 1
                    values[a] = max(values[a], alternative)
            if len(values) != len(active):
                self.stats["deadlines"] += 1
                if sample == 0 and len(values) > 1:
                    totals = values
                break
            for a in active:
                totals[a] += values[a]
        order = sorted(totals, key=totals.get, reverse=True)
        self.stats["changed"] += int(order[0] != ranked[0])
        return order + [a for a in ranked if a not in totals]

    def select_game_action(self, game):
        if game.state.stack[-1].kind in self.widths:
            return self.ranked_actions(game)[0]
        return self.policy(game).select_game_action(game)
