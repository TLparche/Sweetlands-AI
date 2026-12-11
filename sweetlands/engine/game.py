import json
from dataclasses import replace
from operator import index

import numpy as np

from .interpreter import Interpreter, Unavailable
from .layout import GameSpec
from .procedure import Procedure
from .state import Frame

CHANCE = -1
TERMINAL = -2
_PLACEMENTS = {"PLACE_TERRAIN", "PLACE_ROAD", "BUILD"}
_CHANCE = {"CARD_CHANCE", "BLOCK_CHANCE"}


class Game(Interpreter):
    __slots__ = ("_context", "players", "policy", "procedure", "spec", "state")

    def __init__(
        self, ruleset, seed, players=1, topology=None, *, procedure=None, policy="raise"
    ):
        if isinstance(ruleset, GameSpec):
            if topology is not None:
                raise ValueError("compiled spec already contains topology")
            self.spec = ruleset
        else:
            self.spec = GameSpec(ruleset, topology)
        if players not in self.rules.meta.players:
            raise ValueError("unsupported player count")
        if policy not in {"raise", "record"}:
            raise ValueError("unknown unresolved effect policy")
        self.players = players
        self.procedure = procedure if procedure is not None else Procedure()
        self.policy = policy
        cls = type(self.procedure)
        self._context = json.dumps(
            (
                self.spec.signature,
                policy,
                cls.__module__,
                cls.__qualname__,
                self.procedure.configuration(),
            ),
            sort_keys=True,
            separators=(",", ":"),
        )
        self.state = self.procedure.make_state(self.spec, players, seed)
        self.procedure.start(self)
        self._pump()

    @property
    def rules(self):
        return self.spec.rules

    @property
    def layout(self):
        return self.spec.layout

    @property
    def current_actor(self):
        if not self.state.stack:
            return TERMINAL
        frame = self.state.stack[-1]
        return CHANCE if frame.kind in _CHANCE else frame.player

    def is_terminal(self):
        return not self.state.stack

    def scores(self):
        return self.procedure.scores(self)

    def clone(self):
        other = object.__new__(type(self))
        other.spec, other.players, other.procedure = (
            self.spec,
            self.players,
            self.procedure,
        )
        other.policy = self.policy
        other._context = self._context
        other.state = self.state.clone()
        return other

    def state_hash(self):
        return self.state.state_hash(self._context)

    def observe(self, player):
        if not 0 <= player < self.players:
            raise ValueError("unknown player")
        s = self.state
        result = {
            k: np.array(getattr(s, k)[player], copy=True)
            for k in (
                "hand",
                "tableau",
                "resources",
                "income",
                "diamonds",
                "points",
                "terrain",
                "buildings",
                "roads",
                "rabbits",
                "tracks",
                "discs",
                "tech_tiles",
                "support_tiles",
            )
        }
        result.update(
            occupancy=s.occupancy.copy(),
            ground=np.array(self.spec.ground, dtype=np.int32),
            passed=s.passed.copy(),
            round=np.array(s.round),
            phase=np.array(s.phase),
            turn=np.array(s.turn),
            actor=np.array(self.current_actor),
            action_mask=self.legal_mask()
            if player == self.current_actor
            else np.zeros(len(self.layout), dtype=bool),
        )
        return result

    def schedule(self, *frames):
        self.state.stack.extend(reversed(frames))

    def _pump(self):
        s = self.state
        while s.stack:
            f = s.stack[-1]
            p = f.player
            match f.kind:
                case (
                    "TURN"
                    | "CHOICE"
                    | "PAY_CHOICE"
                    | "DRAW_PICK"
                    | "CARD_CHANCE"
                    | "BLOCK_CHANCE"
                    | "PROCEDURE_CHOICE"
                ):
                    return
                case (
                    "DISCARD"
                    | "PLACE_TERRAIN"
                    | "PLACE_ROAD"
                    | "BUILD"
                    | "TRACK"
                    | "TARGET"
                ):
                    if f.minimum == 0:
                        return
                    if f.kind in {"PLACE_TERRAIN", "PLACE_ROAD"}:
                        sites = set()
                        for key in self._targets(f):
                            sites.add(key[1])
                            if len(sites) >= f.minimum:
                                break
                        if len(sites) < f.minimum:
                            raise Unavailable("insufficient placement sites")
                        return
                    if next(self._targets(f), None) is not None:
                        return
                    if self.in_payment:
                        raise Unavailable("cannot complete required payment")
                    s.stack.pop()
                case "EFFECT":
                    s.stack.pop()
                    self.execute(p, f.params[0])
                case "REPEAT":
                    s.stack.pop()
                    if f.remaining > 1:
                        self.schedule(replace(f, remaining=f.remaining - 1))
                    self.effects(p, f.params)
                case "TRIGGER":
                    s.stack.pop()
                    self.schedule(
                        *(
                            Frame("ABILITY", p, (a,))
                            for a in self.abilities(p, *f.params)
                        )
                    )
                case "ABILITY":
                    s.stack.pop()
                    a = f.params[0]
                    if self.active(p, a):
                        if any(
                            parent.kind == "END_ABILITY"
                            and parent.player == p
                            and parent.params[0] is a
                            for parent in s.stack
                        ):
                            self.unresolved(p, "collect", "recursive ability")
                            continue
                        self.schedule(Frame("END_ABILITY", p, (a,)))
                        self.effects(p, [a.effect])
                case "PROCEDURE":
                    s.stack.pop()
                    self.procedure.advance(self, f.params[0], p)
                case "DRAW":
                    s.stack.pop()
                    if f.remaining <= 0:
                        continue
                    if not s.draw_pile.any():
                        s.draw_pile[:] = s.discard_pile
                        s.discard_pile.fill(0)
                    if s.draw_pile.any():
                        self.schedule(
                            replace(f, kind="DRAW_PICK" if f.params else "CARD_CHANCE")
                        )
                    elif self.in_payment and f.minimum:
                        raise Unavailable("empty draw pile")
                case "REVEAL":
                    s.stack.pop()
                    chance = replace(f, kind="BLOCK_CHANCE")
                    if next(self._chance_weights(chance), None):
                        self.schedule(chance)
                case "PAID" | "END_ABILITY":
                    s.stack.pop()
                case "OCCUPY":
                    s.stack.pop()
                    s.occupancy[f.params[0]] = p
                case "PLAY":
                    s.stack.pop()
                    i = f.params[0]
                    s.tableau[p, i] += 1
                    self.schedule(
                        *(
                            Frame("ABILITY", p, (a,))
                            for a in self.rules.cards[i].abilities
                            if a.trigger == "immediate"
                        ),
                        Frame("TRIGGER", p, ("on:play_card",)),
                    )
                case "BUILT":
                    s.stack.pop()
                    i, h = f.params
                    s.buildings[p, h] = i
                    self.schedule(
                        *(
                            Frame("ABILITY", p, (a,))
                            for a in self.rules.buildings[i].abilities
                            if a.trigger == "immediate"
                        ),
                        Frame("TRIGGER", p, ("on:build",)),
                    )
                case "ADVANCE":
                    s.stack.pop()
                    i = f.params[0]
                    s.tracks[p, i] += 1
                    level = self.spec.levels[i].get(int(s.tracks[p, i]))
                    if level:
                        self.effects(p, level.rewards)
                case _:
                    raise ValueError(f"unknown frame {f.kind}")

    @property
    def in_payment(self):
        return any(f.kind == "PAID" for f in self.state.stack)

    def _bill(self, p, costs):
        if costs:
            self.schedule(Frame("PAID", p))
            self.effects(p, costs)

    def can_pay(self, p, costs, *, card=None):
        if not costs:
            return True
        if len(costs) == 1:
            e = costs[0]
            if e.op == "pay" and (
                card is None or all(isinstance(q, int) for q in e.res.values())
            ):
                return all(
                    self.state.resources[p, self.spec.index["resources"][k]]
                    >= self.amount(p, q)
                    for k, q in e.res.items()
                )
            if e.op == "convert":
                return (
                    self.state.resources[p, self.spec.index["resources"][e.from_]]
                    >= e.rate[0]
                )
            if e.op == "discard" and isinstance(e.n, int):
                left = int(self.state.hand[p].sum()) - int(card is not None)
                return (
                    e.up_to
                    or e.n == 0
                    or left - e.n >= self.rules.rounds.hand_floor[self.state.round - 1]
                )
            if e.op == "choice" and e.pick == 1:
                return any(
                    self.can_pay(p, (option,), card=card) for option in e.options
                )
        probe = self.clone()
        probe.state.stack.clear()
        if card is not None:
            probe.state.hand[p, card] -= 1
        probe._bill(p, costs)
        return probe._can_finish()

    def _can_finish(self, key=None):
        try:
            if key is not None:
                self._take(key)
            self._pump()
            if not self.state.stack:
                return True
            f = self.state.stack[-1]
            outcomes = (self.clone()._can_finish(k) for k in self._options(f))
            return all(outcomes) if f.kind in _CHANCE else any(outcomes)
        except Unavailable:
            return False

    def _payment_option(self, key):
        probe = self.clone()
        stack = probe.state.stack
        start = next(i for i, f in enumerate(stack) if f.kind == "PAID")
        del stack[:start]
        return probe._can_finish(key)

    def _conversion_options(self, p):
        for rule in self.rules.conversions:
            if (
                rule.enabled
                and self.condition(p, rule.cond)
                and self.can_pay(p, [rule.effect])
            ):
                yield ("convert", rule.id)

    def _turn_options(self, p):
        s = self.state
        yield ("pass",)
        seen = set()
        for i, (space, slot) in enumerate(self.spec.slots):
            if s.occupancy[i] != -1 or (space.opens_round or 1) > s.round:
                continue
            if self.rules.rounds.slot_policy == "first_open" and space.id in seen:
                continue
            seen.add(space.id)
            if self.can_pay(p, (*space.cost, *slot.cost)):
                yield ("space", space.id, slot.id)
        if int(s.hand[p].sum()) <= self.rules.rounds.hand_floor[s.round - 1]:
            return
        for i in np.flatnonzero(s.hand[p]):
            card = self.rules.cards[i]
            if card.enabled and self.can_pay(p, card.cost, card=i):
                yield ("card", card.id)

    def _targets(self, f):
        p, s, spec = f.player, self.state, self.spec
        allowed = self.procedure.placement_allowed
        match f.kind:
            case "DISCARD":
                for i in np.flatnonzero(s.hand[p]):
                    yield ("discard", self.rules.cards[i].id)
            case "PLACE_TERRAIN":
                for h, i in spec.hexes.items():
                    for t in f.params:
                        if allowed(self, p, "terrain", i, t):
                            yield ("terrain", h, t)
            case "PLACE_ROAD":
                for edge, i in spec.edges.items():
                    if allowed(self, p, "road", i, None):
                        yield ("road", edge)
            case "BUILD":
                for key in f.params:
                    i = spec.index["buildings"][key]
                    b = self.rules.buildings[i]
                    if (
                        b.supply is not None
                        and np.count_nonzero(s.buildings[p] == i) >= b.supply
                    ):
                        continue
                    if self.can_pay(p, b.cost):
                        for h, site in spec.hexes.items():
                            if allowed(self, p, "build", site, key):
                                yield ("build", key, h)
            case "TARGET":
                for h, site in spec.hexes.items():
                    if allowed(self, p, "target", site, None):
                        yield ("target", h)
            case "TRACK":
                for key in f.params:
                    i = spec.index["tracks"][key]
                    pos, limit = s.tracks[p, i], spec.track_limit[i]
                    track = self.rules.tracks[i]
                    if pos >= limit:
                        if track.overflow:
                            yield ("track", key)
                    elif pos + 1 != limit or self.can_pay(p, track.final_entry_cost):
                        yield ("track", key)

    def _options(self, f):
        if f.kind in _CHANCE:
            yield from (key for key, _ in self._chance_weights(f))
        elif f.kind == "PROCEDURE_CHOICE":
            yield from (
                ("procedure", *option) for option in self.procedure.options(self, f)
            )
        elif f.kind == "TURN":
            yield from self._turn_options(f.player)
        elif f.kind in {"CHOICE", "PAY_CHOICE"}:
            yield from ((f.kind.lower(), str(i)) for i, _ in f.params)
        elif f.kind == "DRAW_PICK":
            yield ("draw_one",)
            yield ("stop",)
        else:
            yield from self._targets(f)
            if not f.minimum:
                yield ("stop",)
        if (
            self.rules.conversions
            and (f.kind == "TURN" or f.kind in _PLACEMENTS)
            and f.free_used < self.procedure.free_limit
            and not self.in_payment
        ):
            yield from self._conversion_options(f.player)

    def legal_actions(self):
        if self.is_terminal():
            return []
        keys = filter(self._available, self._options(self.state.stack[-1]))
        return sorted({self.layout.encode(*key) for key in keys})

    def _available(self, key):
        if self.in_payment:
            return self._payment_option(key)
        stack = self.state.stack
        f = stack[-1]
        if key[0] == "convert" and f.kind == "TURN":
            return True
        if key[0] in {"road", "target", "terrain"}:
            plain = key[0] != "terrain" or not (
                (tile := self.spec.tiles[self.spec.hexes[key[1]]]) and tile.bonus
            )
            next_turn = (
                len(stack) > 1
                and stack[-2].kind == "PROCEDURE"
                and stack[-2].params == ("next",)
                and type(self.procedure) is Procedure
                and not self.state.passed[f.player]
            )
            if plain and (
                (f.remaining > 1 and f.minimum <= 1) or (f.remaining == 1 and next_turn)
            ):
                return True
        probe = self.clone()
        try:
            probe._take(key)
            probe._pump()
            return probe._choice_possible()
        except Unavailable:
            return False
        except NotImplementedError:
            pass
        return True

    def _choice_possible(self):
        stack = self.state.stack
        if stack and stack[-1].kind == "CHOICE":
            return any(self._available(k) for k in self._options(stack[-1]))
        return True

    def legal_mask(self):
        mask = np.zeros(len(self.layout), dtype=bool)
        mask[self.legal_actions()] = True
        return mask

    def _chance_weights(self, f):
        if f.kind == "CARD_CHANCE":
            for i in np.flatnonzero(self.state.draw_pile):
                yield (
                    ("chance_card", self.rules.cards[i].id),
                    int(self.state.draw_pile[i]),
                )
        else:
            deck = f.params[0]
            for i, (d, c) in enumerate(self.spec.blocks):
                if d == deck and self.state.block_pile[i]:
                    yield ("chance_block", d, c), 1

    def chance_outcomes(self):
        if self.current_actor != CHANCE:
            raise ValueError("expected a chance node")
        weights = list(self._chance_weights(self.state.stack[-1]))
        total = sum(w for _, w in weights)
        return [(self.layout.encode(*key), w / total) for key, w in weights]

    def sample_chance(self):
        outcomes = self.chance_outcomes()
        before = self.state.clone()
        u = self.state.rng.random()
        for action, probability in outcomes:
            u -= probability
            if u < 0:
                break
        self._transition(action, before)
        return action

    def apply_chance(self, outcome):
        if self.current_actor != CHANCE:
            raise ValueError("expected a chance node")
        self.apply(outcome)

    def apply(self, action):
        action = index(action)
        key = self.layout.decode(action)
        if (
            self.is_terminal()
            or key not in self._options(self.state.stack[-1])
            or (self.in_payment and not self._payment_option(key))
        ):
            raise ValueError("illegal action")
        before = self.state.clone()
        if self.current_actor == CHANCE:
            self.state.rng.random()
        self._transition(action, before)

    def _transition(self, action, before):
        try:
            self._take(self.layout.decode(action))
            self._pump()
            if not self._choice_possible():
                raise Unavailable("no feasible choice")
        except Exception:
            self.state = before
            raise

    def _take(self, key):
        s, spec = self.state, self.spec
        f = s.stack.pop()
        p, args = f.player, key[1:]
        kind = key[0]
        if f.kind == "PROCEDURE_CHOICE":
            self.procedure.choose(self, f, args)
            return
        if kind == "convert":
            self.schedule(replace(f, free_used=f.free_used + 1))
            rule = self.rules.conversions[spec.index["conversions"][args[0]]]
            self._bill(p, [rule.effect])
            return
        if kind == "stop":
            return
        if f.kind == "TURN":
            self.schedule(Frame("PROCEDURE", p, ("next",)))
        elif kind == "draw_one":
            self.schedule(replace(f, kind="CARD_CHANCE"))
            return
        elif f.remaining > 1:
            params = f.params
            if f.kind in {"CHOICE", "PAY_CHOICE"}:
                params = tuple((i, e) for i, e in params if i != int(args[0]))
            again = "DRAW" if f.kind == "CARD_CHANCE" else f.kind
            self.schedule(
                replace(
                    f,
                    kind=again,
                    params=params,
                    remaining=f.remaining - 1,
                    minimum=max(0, f.minimum - 1),
                )
            )
        match kind:
            case "pass":
                s.passed[p] = True
                self.schedule(Frame("TRIGGER", p, ("pass",)))
            case "space":
                i = spec.slot_index[args]
                space, slot = spec.slots[i]
                self.effects(p, (*space.rewards, *slot.rewards))
                self.schedule(Frame("OCCUPY", p, (i,)))
                self._bill(p, (*space.cost, *slot.cost))
            case "card":
                i = spec.index["cards"][args[0]]
                s.hand[p, i] -= 1
                self.schedule(Frame("PLAY", p, (i,)))
                self._bill(p, self.rules.cards[i].cost)
            case "choice" | "pay_choice":
                self.effects(p, [dict(f.params)[int(args[0])]])
            case "discard" | "chance_card":
                i = spec.index["cards"][args[0]]
                if kind == "discard":
                    s.hand[p, i] -= 1
                    s.discard_pile[i] += 1
                else:
                    s.draw_pile[i] -= 1
                    s.hand[p, i] += 1
            case "chance_block":
                d, c = args
                s.block_pile[spec.block_ids[args]] = False
                deck = self.rules.solo_decks[spec.index["solo_decks"][d]]
                card = next(card for card in deck.cards if card.id == c)
                for block in card.blocks:
                    i = spec.slot_index[block.space, block.slot]
                    if s.occupancy[i] == -1:
                        s.occupancy[i] = -2
            case "terrain":
                h, t = args
                i = spec.hexes[h]
                s.terrain[p, i] = spec.index["terrain_types"][t]
                tile = spec.tiles[i]
                if tile:
                    self.effects(p, tile.bonus)
            case "road":
                s.roads[p, spec.edges[args[0]]] = True
            case "target":
                s.rabbits[p, spec.hexes[args[0]]] = True
            case "build":
                b, h = args
                i = spec.index["buildings"][b]
                self.schedule(Frame("BUILT", p, (i, spec.hexes[h])))
                self._bill(p, self.rules.buildings[i].cost)
            case "track":
                i = spec.index["tracks"][args[0]]
                track = self.rules.tracks[i]
                limit = spec.track_limit[i]
                if s.tracks[p, i] == limit:
                    self.effects(p, track.overflow)
                else:
                    self.schedule(Frame("ADVANCE", p, (i,)))
                    if s.tracks[p, i] + 1 == limit:
                        self._bill(p, track.final_entry_cost)
            case _:
                raise ValueError(f"unknown action {kind}")
