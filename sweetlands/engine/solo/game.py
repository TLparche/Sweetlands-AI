from dataclasses import replace

import numpy as np

from sweetlands.engine.game import CHANCE, Game
from sweetlands.engine.state import Frame
from sweetlands.ruleset import dsl

from .board import BoardActions
from .effects import SoloEffects
from .procedure import SoloProcedure, decision, stage
from .search import CardSearch
from .spec import SoloSpec


class BoardGame(SoloEffects, CardSearch, BoardActions, Game):
    __slots__ = ()

    def stage(self, name, *args):
        return stage(name, *args, player=self.state.turn)

    def decision(self, name, *args):
        return decision(name, *args, player=self.state.turn)

    def space_rewards(self, space, rewards):
        p = self.state.turn
        return (
            self.stage("build_space", e, space.id)
            if e.op in ("build", "build_on")
            else Frame("EFFECT", p, (e,))
            for e in rewards
        )

    def scored_state(self):
        if self.state.phase == "terminal":
            return self.state
        probe = self.clone()
        s = probe.state
        s.stack.clear()
        s.breakdown.fill(0)
        s.points[:, self.spec.index["score_kinds"][self.spec.settings.score]] = 0
        probe.schedule(stage("finish"))
        probe._pump()
        if not probe.is_terminal():
            raise ValueError("score preview requires a decision")
        return s

    def modifier(self, p, target):
        s = self.state
        total = s.modifiers[p].get(target, 0)
        for section, i, a in self.spec.passive:
            if a.effect.op == "modifier" and a.effect.target != target:
                continue
            if section == "cards" and self.procedure.card_effects == "skip":
                continue
            if section == "characters":
                n = int(s.characters[p] == i)
            elif section == "personal_boards":
                n = int(s.boards[p] == i)
            elif section == "buildings":
                n = np.count_nonzero(s.buildings[p] == i)
            else:
                counts = s.tableau if section == "cards" else getattr(s, section)
                n = int(counts[p, i])
            if n and self.active(p, a):
                total += n * self._ongoing_delta(p, target, a.effect)
        return total

    def can_pay(self, p, costs, *, card=None):
        if not costs:
            return True
        if len(costs) == 1 and costs[0].op in ("pay", "discard", "convert", "choice"):
            return super().can_pay(p, costs, card=card)
        resources = {}
        discarded = diamonds = discs = 0
        group = ()
        flexible = 0
        for e in costs:
            if e.op == "pay" and all(isinstance(q, int) for q in e.res.values()):
                for k, v in e.res.items():
                    resources[k] = resources.get(k, 0) + self.amount(p, v)
            elif e.op == "discard" and not e.up_to and isinstance(e.n, int):
                discarded += self.amount(p, e.n)
            elif e.op == "diamond" and isinstance(e.q, int) and e.q < 0:
                diamonds -= e.q
            elif e.op == "return_disc":
                discs += 1
            elif (
                e.op == "repeat"
                and not group
                and isinstance(e.times, int)
                and e.effect.op == "choice"
                and e.effect.pick == 1
                and all(
                    o.op == "pay" and list(o.res.values()) == [1]
                    for o in e.effect.options
                )
            ):
                group = {next(iter(o.res)) for o in e.effect.options}
                flexible = e.times
            else:
                return super().can_pay(p, costs, card=card)
        s = self.state
        if (
            discarded
            and int(s.hand[p].sum()) - int(card is not None) - discarded
            < self.rules.rounds.hand_floor[s.round - 1]
        ):
            return False
        ix = self.spec.index["resources"]
        return (
            s.diamonds[p] >= diamonds
            and s.discs[p] >= discs
            and all(s.resources[p, ix[k]] >= v for k, v in resources.items())
            and (
                not flexible
                or sum(s.resources[p, ix[k]] - resources.get(k, 0) for k in group)
                >= flexible
            )
        )

    def _conversion_options(self, p):
        for rule in self.rules.conversions:
            if not rule.enabled or not self.condition(p, rule.cond):
                continue
            cost = rule.cost if rule.cost is not None else [rule.effect]
            if self.can_pay(p, cost) and (
                rule.cost is None or self._reward_possible(rule.effect)
            ):
                yield ("convert", rule.id)

    def _reward_possible(self, e):
        if e.op == "choice":
            return sum(self._reward_possible(v) for v in e.options) >= e.pick
        if e.op in ("place_terrain", "place_road") and e.min:
            f = Frame(e.op.upper(), self.state.turn, tuple(getattr(e, "types", ())))
            return next(self._targets(f), None) is not None
        return True

    def _price(self, i):
        p = self.state.turn
        cfg = self.spec.settings
        card = self.rules.cards[i]
        quote = cfg.prices.get(card.id)
        amount = None
        if (
            len(card.cost) == 1
            and card.cost[0].op == "pay"
            and set(card.cost[0].res) == {cfg.money}
            and (not quote or not isinstance(card.cost[0].res[cfg.money], int))
        ):
            amount = self.amount(p, card.cost[0].res[cfg.money])
        elif quote:
            amount = quote.base - self.owned_icons(p, quote.icon) * quote.discount
        if amount is None:
            return card.cost
        amount = max(0, amount + self.modifier(p, "play_card.gold_cost"))
        return [dsl.Resources(op="pay", res={cfg.money: amount})]

    def owned_icons(self, p, icon):
        s = self.state
        return self.rules.characters[s.characters[p]].icons.count(icon) + sum(
            self.spec.card_icons[i].get(icon, 0) * int(s.tableau[p, i])
            for i in np.flatnonzero(s.tableau[p])
        )

    def area_cost(self, space, *, modifiers=True):
        fees = space.build_surcharge
        costs = list(space.cost)
        if fees and not self.procedure.surcharge_each:
            costs.append(dsl.Resources(op="pay", res=fees))
        return costs

    def _space_cost(self, space, slot, disc):
        return [e for e in slot.cost if not disc or e.op != "discard"] + self.area_cost(
            space
        )

    def _turn_options(self, p):
        s = self.state
        yield ("pass",)
        seen = set()
        for i, (space, slot) in enumerate(self.spec.slots):
            if (
                s.occupancy[i] != -1
                or (space.opens_round or 1) > s.round
                or space.id in seen
            ):
                continue
            if self.rules.rounds.slot_policy == "first_open":
                seen.add(space.id)
            hand_cost = self._space_cost(space, slot, False)
            hand = self.can_pay(p, hand_cost) and self._space_possible(space, hand_cost)
            disc = (
                s.discs[p]
                and self.rules.rounds.personal_disc_waives_hand_cost
                and self.can_pay(p, disc_cost := self._space_cost(space, slot, True))
                and self._space_possible(space, disc_cost)
            )
            if hand:
                yield ("space", space.id, slot.id)
            if disc:
                yield ("procedure", "disc", space.id, slot.id)
        if int(s.hand[p].sum()) > self.rules.rounds.hand_floor[s.round - 1]:
            for i in np.flatnonzero(s.hand[p]):
                c = self.rules.cards[i]
                if c.enabled and self.can_pay(p, self._price(i), card=i):
                    yield ("card", c.id)
        for i in np.flatnonzero(s.tech_tiles[p]):
            t = self.rules.tech_tiles[i]
            if not s.personal.flips_used[i] and any(
                a.trigger == "on:flip" and self.active(p, a) for a in t.abilities
            ):
                yield ("procedure", "flip", t.id)

    def _space_possible(self, space, costs=None):
        p = self.state.turn
        s, spec = self.state, self.spec
        for e in space.rewards:
            if e.op in ("build", "build_on"):
                sites = (s.personal.flipped | spec.capital_mask) & (s.buildings[p] < 0)
                if e.op == "build_on":
                    sites &= s.terrain[p] == spec.index["terrain_types"][e.terrain]
                if not np.any(sites):
                    return False
                cost = self.area_cost(space) if costs is None else costs
                for k in e.kinds:
                    row = self._row(k)
                    if self.condition(p, row.requires) and any(
                        self.can_pay(p, cost + self._costs(row, slot, space.id))
                        for slot in self.available_slots(row)
                    ):
                        break
                else:
                    return False
            if e.op == "rabbit":
                n = int(s.rabbits[p].sum())
                if n < len(spec.settings.rabbits) and (
                    self.position(spec.settings.food)
                    < spec.settings.rabbits[n].position
                    or not np.any((s.buildings[p] >= 0) & ~s.rabbits[p])
                ):
                    return False
        return True

    def _targets(self, f):
        p = self.state.turn
        if f.kind == "PLACE_TERRAIN":
            spec, s = self.spec, self.state
            for h in np.flatnonzero(s.terrain[p] < 0):
                ground = spec.ground[h]
                if ground >= 0:
                    terrain = self.rules.terrain_types[ground].id
                    if terrain in f.params and self.procedure.placement_allowed(
                        self, p, "terrain", h, terrain
                    ):
                        yield ("terrain", spec.topology.cells[h][0], terrain)
        elif f.kind == "BUILD":
            space, terrain, *kinds = f.params
            for k in kinds:
                if self._slots_for(k, space):
                    for h, i in self.spec.hexes.items():
                        if (
                            terrain is not None
                            and self.state.terrain[f.player, i]
                            != self.spec.index["terrain_types"][terrain]
                        ):
                            continue
                        if self.procedure.placement_allowed(
                            self, f.player, "build", i, k
                        ):
                            yield ("build", k, h)
        elif f.kind == "TRACK":
            for key in f.params:
                if next(self.marker_options(key), None) is not None:
                    yield ("track", key)
        else:
            yield from super()._targets(f)

    def _options(self, f):
        if f.kind == "TURN":
            yield from self._turn_options(f.player)
            limit = self.procedure.free_limit
            if (
                self.state.phase == "action"
                and not self.in_payment
                and (limit is None or f.free_used < limit)
            ):
                yield from self._conversion_options(f.player)
        elif f.kind in {"BUILD", "PLACE_TERRAIN", "PLACE_ROAD"}:
            yield from self._targets(f)
            if not f.minimum:
                yield ("stop",)
        else:
            yield from super()._options(f)

    def _available(self, key):
        f = self.state.stack[-1]
        if f.kind == "DISCARD" and (
            not self.in_payment
            or (len(self.state.stack) > 1 and self.state.stack[-2].kind == "PAID")
        ):
            return True
        if f.kind in ("CHOICE", "PAY_CHOICE") and f.remaining == 1:
            e = dict(f.params)[int(key[1])]
            if not self.in_payment and e.op in (
                "gain",
                "gain_income",
                "points",
                "draw",
                "modifier",
                "take_disc",
            ):
                return True
            if (
                e.op == "pay"
                and len(self.state.stack) > 1
                and self.state.stack[-2].kind == "PAID"
            ):
                return self.can_pay(f.player, [e])
        if self.current_actor == CHANCE and not self.in_payment:
            return True
        if (
            f.kind
            in {
                "TURN",
                "BUILD",
                "TARGET",
                "TRACK",
                "PLACE_TERRAIN",
                "PLACE_ROAD",
                "PROCEDURE_CHOICE",
            }
            and not self.in_payment
        ):
            return True
        return super()._available(key)

    def _take(self, key):
        p = self.state.turn
        s, spec = self.state, self.spec
        f = s.stack[-1]
        kind, *args = key
        if f.kind == "PROCEDURE_CHANCE":
            s.stack.pop()
            self.take_search_chance(f, key)
            return
        if f.kind == "CARD_CHANCE":
            s.deck_top[0] = -1
        if f.kind == "PROCEDURE_CHOICE":
            return super()._take(key)
        if kind == "convert":
            rule = self.rules.conversions[spec.index["conversions"][args[0]]]
            s.stack.pop()
            s.personal.eligible[:] = s.personal.flipped
            self.schedule(replace(f, free_used=f.free_used + 1))
            if rule.cost is None:
                self._bill(p, [rule.effect])
            else:
                self.effects(p, [rule.effect])
                self._bill(p, rule.cost)
            return
        if f.kind == "TURN" and (kind in {"card", "space"} or kind == "procedure"):
            s.stack.pop()
            s.personal.eligible[:] = s.personal.flipped
            self.schedule(self.stage("next"))
            if kind == "card":
                i = spec.index["cards"][args[0]]
                costs = self._price(i)
                s.hand[p, i] -= 1
                self.schedule(self.stage("played", i))
                self._bill(p, costs)
            elif kind == "procedure" and args[0] == "flip":
                i = spec.index["tech_tiles"][args[1]]
                s.personal.flips_used[i] = True
                self.schedule(
                    *(
                        Frame("ABILITY", p, (a,))
                        for a in self.rules.tech_tiles[i].abilities
                        if a.trigger == "on:flip"
                    )
                )
            else:
                disc = kind == "procedure"
                i = spec.slot_index[tuple(args[-2:])]
                space, slot = spec.slots[i]
                if disc:
                    s.discs[p] -= 1
                self.schedule(
                    Frame("OCCUPY", p, (i,)),
                    *self.space_rewards(space, (*space.rewards, *slot.rewards)),
                )
                self._bill(p, self._space_cost(space, slot, disc))
            return
        if kind == "pass":
            s.personal.eligible[:] = s.personal.flipped
            s.personal.pass_icons[1] = self.industry_icons()
        if kind == "stop" or kind not in {
            "build",
            "track",
            "target",
            "road",
            "terrain",
        }:
            return super()._take(key)
        s.stack.pop()
        if f.remaining > 1:
            self.schedule(
                replace(f, remaining=f.remaining - 1, minimum=max(0, f.minimum - 1))
            )
        if kind == "build":
            k, h = args
            space = f.params[0]
            slots = self._slots_for(k, space)
            if len(slots) > 1:
                self.schedule(self.decision("row", k, h, space))
            else:
                self._construct(k, h, space, slots[0])
        elif kind == "track":
            k = args[0]
            choices = list(self.marker_options(k))
            if len(choices) > 1:
                self.schedule(self.decision("marker", k))
            else:
                self._move_marker(k, choices[0])
        elif kind == "target":
            h = spec.hexes[args[0]]
            n = int(s.rabbits[p].sum())
            s.rabbits[p, h] = True
            self.schedule(Frame("TRIGGER", p, ("on:place_rabbit",)))
            self.effects(p, spec.settings.rabbits[n].rewards)
        elif kind == "terrain":
            h, t = args
            faces = self.face_options(t)
            if len(faces) > 1:
                self.schedule(self.decision("face", h, t))
            else:
                self._terrain(h, t, faces[0])
        else:
            e = spec.edges[args[0]]
            s.roads[p, e] = True
            self.continue_solo("zones")
            self.effects(
                p,
                [
                    reward
                    for h in sorted(spec.edge_cells[e])
                    for reward in self.flip_rewards(h)
                ],
            )


class SoloGame(BoardGame):
    __slots__ = ()

    def __init__(self, ruleset, seed, *, geometry=None, character=None, procedure=None):
        if isinstance(ruleset, SoloSpec):
            if geometry is not None:
                raise ValueError("compiled spec already contains geometry")
            spec = ruleset
        else:
            spec = SoloSpec(ruleset, geometry)
        if procedure is None:
            procedure = SoloProcedure(character=character)
        elif character is not None:
            procedure = replace(procedure, character=character)
        super().__init__(spec, seed, procedure=procedure)

    def score_breakdown(self):
        scored = self.scored_state()
        return {
            r.id: int(scored.breakdown[i]) for i, r in enumerate(self.rules.scoring)
        }

    def tier(self):
        return sum(
            int(self.scores()[0]) > n
            for n in self.rules.rounds.solo_thresholds_exclusive
        )

    def observe(self, player=0):
        result = super().observe(player)
        result.update(
            {key: getattr(self.state, key).copy() for key in self.state.extra}
        )
        result["characters"] = self.state.characters.copy()
        result["boards"] = self.state.boards.copy()
        return result
