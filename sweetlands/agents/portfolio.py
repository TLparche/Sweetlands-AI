import json
from collections import deque
from functools import cached_property, lru_cache
from pathlib import Path
from time import perf_counter

import numpy as np

from sweetlands.engine import CHANCE

from .simulation import public_clone
from .strategy import StrategyAgent, _Decision


def _distances(neighbors, groups):
    distances = []
    for group in groups:
        values = np.full(len(neighbors), len(neighbors), dtype=int)
        frontier = deque(group)
        values[list(group)] = 0
        while frontier:
            h = frontier.popleft()
            for n in neighbors[h]:
                if values[n] > values[h] + 1:
                    values[n] = values[h] + 1
                    frontier.append(n)
        distances.append(values)
    return np.asarray(distances).reshape(len(distances), len(neighbors))


@lru_cache(maxsize=16)
def goal_distances(spec):
    groups = [*spec.ports, *(cells for cells, _ in spec.draw_zones)]
    return _distances(spec.neighbors, groups)


def remaining_distances(game):
    occupied = (game.state.terrain[0] >= 0) | game.spec.capital_mask
    return goal_distances(game.spec)[:, occupied].min(axis=1)


class _PlanDecision(_Decision):
    @cached_property
    def remaining(self):
        return remaining_distances(self.g)

    @cached_property
    def locations(self):
        distances = goal_distances(self.spec)
        port_count = len(self.spec.ports)
        weight = np.full(len(distances), self.stage["zone"], dtype=float)
        weight[:port_count] = self.stage["port"]
        weight[port_count:] *= ~self.s.active_zones
        gain = np.maximum(self.remaining[:, None] - distances, 0)
        utility = (gain * (weight / np.maximum(1, self.remaining))[:, None]).sum(0)
        if self.stage["delay"]:
            endpoints = (self.remaining[:port_count, None] > 0) & (
                distances[:port_count] == 0
            )
            utility -= self.stage["delay"] * endpoints.any(axis=0)
        return utility

    def priority(self, key):
        score = super().priority(key)
        if key[0] == "terrain":
            score += self.locations[self.spec.hexes[key[1]]]
            if self.stage.get("terrain_reward"):
                score += self.stage["terrain_reward"] * self.face_values[key[2]]
        return score

    @cached_property
    def face_values(self):
        return {
            k: max(
                (
                    sum(self.effect(e) for e in self.spec.settings.faces[i].rewards)
                    for i in self.g.face_options(k)
                ),
                default=0,
            )
            for k in self.spec.faces
        }

    def space(self, action, index):
        score = super().space(action, index)
        if (
            action in ("build", "multi_build")
            and np.count_nonzero(self.built >= 0) < self.stage["build_target"]
        ):
            score += self.w["build_deficit"]
        if action in ("industry", "multi_industry") and self.p.get("gate_building"):
            if not self.markers:
                return -self.w["stop"]
            if self.stage.get("marker_targets") and self.marker_deficit:
                score += self.w["advance_deficit"]
        return score + self.stage.get("space_bonus", {}).get(action, 0)

    @cached_property
    def markers(self):
        key = self.spec.settings.industry
        i = self.spec.index["tracks"][key]
        positions = (self.s.tracks[0, i], self.s.second[i])
        return {
            m: positions[m]
            for m in self.g.marker_options(key)
            if positions[m] < self.spec.track_limit[i]
        }

    @cached_property
    def marker_deficit(self):
        return {
            m: gap
            for m, pos in self.markers.items()
            if (gap := self.stage["marker_targets"][m] - pos) > 0
        }

    def build(self, key, cell):
        value = super().build(key, cell)
        if key == self.p.get("gate_building") and not self.markers:
            value += self.w["gate"]
        target = self.stage.get("row_targets", {}).get(key)
        if (
            target
            and np.count_nonzero(self.built == self.spec.index["buildings"][key])
            < target
        ):
            value += self.stage["row_priority"][key]
        return value

    def track(self, key):
        value = super().track(key)
        if key == self.spec.settings.industry and self.stage.get("marker_targets"):
            return value + self.stage["advance_value"] if self.marker_deficit else 0
        return value

    def purchase_plan(self):
        ordinary = super().purchase_plan()
        if self.stage.get("build_supply"):
            return max(ordinary, self.build_purchase, key=lambda pair: pair[0])
        return ordinary

    def conversion(self, key):
        if self.p["conversions"].get(key) == "draw" and self.hand <= 0:
            return self.stage.get("draw_empty", 0)
        return super().conversion(key)

    @cached_property
    def build_purchase(self):
        best = (-self.w["stop"], None)
        if not self.open_sites.any():
            return best
        for area, action, i, slot in self.open_purchases(("build", "multi_build")):
            allowed = {k for e in area.rewards if e.op == "build" for k in e.kinds}
            for key, target in self.stage["row_targets"].items():
                if (
                    key not in allowed
                    or np.count_nonzero(self.built == self.spec.index["buildings"][key])
                    >= target
                ):
                    continue
                row = self.g._row(key)
                if not self.g.condition(0, row.requires):
                    continue
                for place in self.g.available_slots(row):
                    costs = self.g._space_cost(
                        area, slot, bool(self.s.discs[0])
                    ) + self.g._costs(row, place, area.id)
                    required = {}
                    for e in costs:
                        if e.op == "pay":
                            for k, q in e.res.items():
                                required[k] = required.get(k, 0) + self.g.amount(0, q)
                    money = self.spec.settings.money
                    funds = self.stock(money) - required.pop(money, 0)
                    gaps = {k: max(0, v - self.stock(k)) for k, v in required.items()}
                    missing = sum(gaps.values())
                    if missing and missing * self.p["purchase_price"] <= funds:
                        value = (
                            self.purchase_value(action, i, missing)
                            + self.stage["build_supply"]
                        )
                        if value > best[0]:
                            best = value, max(gaps, key=gaps.get)
        return best

    def card(self, key):
        card = self.g.rules.cards[self.spec.index["cards"][key]]
        color = self.p["automation"]
        bonus = self.stage["card_bonus"] * sum(
            self.effect(a.effect)
            for a in card.abilities
            if a.trigger in self.stage["triggers"]
        )
        if self.stage.get("install_bonus"):
            i = self.spec.index["cards"][key]
            if any(
                self.spec.settings.columns[g] == color
                for g in self.g.install_groups(i, False)
            ):
                bonus += self.stage["install_bonus"] * sum(
                    self.effect(a.effect)
                    for a in card.abilities
                    if a.trigger == "on:industry_bonus"
                )
        elif card.color == color:
            bonus += self.w["automation"] * sum(
                self.effect(a.effect)
                for a in card.abilities
                if a.trigger in ("on:industry_bonus", "immediate")
            )
        return super().card(key) + bonus

    def procedure(self, name, *args):
        if name == "install":
            color = self.spec.settings.columns[args[-1]]
            return self.w["automation"] if color == self.p["automation"] else -1
        if name == "group" and self.frame.params[0] == "industry":
            return sum(
                self.effect(a.effect)
                for i in self.g.installed_in_order(args[-1])
                for a in self.g.rules.cards[i].abilities
                if a.trigger == "on:industry_bonus"
            ) + (self.spec.settings.columns[args[-1]] == self.p["automation"])
        if name == "marker" and self.frame.params[1] == self.spec.settings.industry:
            if self.stage.get("marker_targets"):
                return self.marker_deficit.get(int(args[-1]), 0)
            return self.markers.get(int(args[-1]), -1)
        return super().procedure(name, *args)


class PlanAgent(StrategyAgent):
    def decision(self, game):
        return _PlanDecision(game, self.profile)


def terminal_sample(game, policy, seed, action=None, deadline=None, stats=None):
    child = public_clone(game)
    child.state.rng.bit_generator.state = np.random.PCG64(seed).state
    if hasattr(policy, "for_sample"):
        policy = policy.for_sample(seed, deadline)
    if action is not None:
        child.apply(action)
    while not child.is_terminal():
        if deadline is not None and perf_counter() >= deadline:
            return None
        if child.current_actor == CHANCE:
            child.sample_chance()
        else:
            if stats is not None and child.state.stack[-1].kind == "TURN":
                stats["continuation_turns"] += 1
            child.apply(policy.select_game_action(child))
    return float(child.scores()[0])


class PortfolioAgent:
    def __init__(self, seed, config, *, selection="fixed"):
        self.config = (
            json.loads(Path(config).read_bytes())
            if isinstance(config, (str, Path))
            else config
        )
        if selection not in ("fixed", "hand", "simulate"):
            raise ValueError("invalid plan selection")
        self.selection = selection
        self.rng = np.random.default_rng(seed)
        self.plan_id = None
        self.plans = {
            k: PlanAgent(seed, v) if "automation" in v else StrategyAgent(seed, v)
            for k, v in self.config["plans"].items()
        }

    def hand_score(self, game, rule):
        ch = game.rules.characters[game.state.characters[0]].id
        hand = game.state.hand[0]
        value = rule["characters"].get(ch, 0)
        for i in np.flatnonzero(hand):
            value += hand[i] * rule["cards"].get(game.rules.cards[i].id, 0)
        for space in rule["spaces"]:
            first = game.rules.spaces[game.spec.index["spaces"][space]].slots[0]
            if game.state.occupancy[game.spec.slot_index[space, first.id]] != -1:
                value -= rule["block_cost"]
        return value

    def policy(self, game):
        ch = game.rules.characters[game.state.characters[0]].id
        fixed = self.config["fixed"][ch]
        if self.plan_id is None and (
            self.selection == "fixed" or game.state.stack[-1].kind == "TURN"
        ):
            if self.selection == "fixed":
                self.plan_id = fixed
            elif self.selection == "hand":
                rules = self.config["hand"]
                self.plan_id = max(rules, key=lambda k: self.hand_score(game, rules[k]))
            else:
                seeds = self.rng.integers(2**63 - 1, size=self.config["samples"])
                if not len(seeds):
                    raise ValueError("plan selection needs positive samples")
                self.plan_id = max(
                    self.plans,
                    key=lambda k: sum(
                        terminal_sample(game, self.plans[k], seed) for seed in seeds
                    ),
                )
        return self.plans[self.plan_id or fixed]

    def select_game_action(self, game):
        return self.policy(game).select_game_action(game)
