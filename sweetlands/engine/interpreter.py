import operator

import numpy as np

from sweetlands.ruleset import dsl

from .state import Frame


class Unavailable(ValueError):
    pass


_COMPARISONS = {
    key: getattr(operator, key) for key in ("eq", "ne", "lt", "le", "gt", "ge")
}
_OWNED = (
    "characters",
    "personal_boards",
    "cards",
    "tech_tiles",
    "support_tiles",
    "buildings",
)


class Interpreter:
    __slots__ = ()

    def quantity(self, p, expr):
        match expr:
            case int():
                return expr
            case dsl.Count(count=key):
                sel = self.rules.selectors[self.spec.index["selectors"][key]]
                return self.procedure.count(self, p, sel)
            case dsl.Level(level=key):
                return int(self.state.tracks[p, self.spec.index["tracks"][key]])
            case dsl.Multiply(mul=(left, right)):
                return self.quantity(p, left) * self.quantity(p, right)
            case dsl.Minimum(min=values):
                return min(self.quantity(p, v) for v in values)
            case dsl.Maximum(max=values):
                return max(self.quantity(p, v) for v in values)
            case dsl.FloorDiv(floor_div=(num, den)):
                return self.quantity(p, num) // den
            case dsl.Subtract(sub=(left, right)):
                return max(0, self.quantity(p, left) - self.quantity(p, right))
            case _:
                raise TypeError(f"unknown quantity {expr!r}")

    def amount(self, p, expr):
        n = self.quantity(p, expr)
        if n < 0:
            raise ValueError("negative effect amount")
        return n

    def condition(self, p, cond):
        s, idx = self.state, self.spec.index
        match cond:
            case None:
                return True
            case dsl.Compare():
                return _COMPARISONS[cond.cmp](
                    self.quantity(p, cond.left), self.quantity(p, cond.right)
                )
            case dsl.Holding():
                return s.resources[p, idx["resources"][cond.resource]] >= cond.at_least
            case dsl.TrackLevel():
                return s.tracks[p, idx["tracks"][cond.track]] >= cond.at_least
            case dsl.Round():
                return s.round == cond.number
            case dsl.Players():
                return self.players == cond.number
            case dsl.Junction():
                combine = all if cond.test == "all" else any
                return combine(self.condition(p, c) for c in cond.conditions)
            case _:
                raise TypeError(f"unknown condition {cond!r}")

    def abilities(self, p, trigger, section=None):
        r = self.rules
        if section is None:
            programmed = False
            for rules in (r.income, r.passing, r.scoring):
                for rule in rules:
                    if rule.enabled and rule.trigger == trigger:
                        programmed = True
                        yield rule
            if programmed and trigger in {"income", "pass", "endgame"}:
                return
        for group in _OWNED if section is None else (section,):
            for item in self.procedure.owned(self, p, group):
                yield from (a for a in item.abilities if a.trigger == trigger)

    def active(self, p, ability):
        building = getattr(ability, "requires_building", None)
        return self.condition(p, ability.cond) and (
            building is None
            or np.any(self.state.buildings[p] == self.spec.index["buildings"][building])
        )

    def modifier(self, p, target):
        total = self.state.modifiers[p].get(target, 0)
        for ability in self.abilities(p, "ongoing"):
            if self.active(p, ability):
                total += self._ongoing_delta(p, target, ability.effect)
        return total

    def _ongoing_delta(self, p, target, e):
        match e:
            case dsl.Modifier():
                return self.quantity(p, e.delta) if e.target == target else 0
            case dsl.Sequence():
                return sum(self._ongoing_delta(p, target, child) for child in e.effects)
            case dsl.Conditional():
                child = e.then if self.condition(p, e.cond) else e.else_
                return self._ongoing_delta(p, target, child) if child else 0
            case dsl.Repeat():
                return self._repetitions(p, e) * self._ongoing_delta(
                    p, target, e.effect
                )
            case _:
                return 0

    def _repetitions(self, p, e):
        if e.times is not None:
            return self.amount(p, e.times)
        selector = self.rules.selectors[self.spec.index["selectors"][e.per]]
        return self.procedure.count(self, p, selector)

    def unresolved(self, p, op, ref):
        if self.policy == "raise":
            raise NotImplementedError(f"unresolved effect {op}: {ref}")
        self.state.log.append((p, op, ref))

    def effects(self, p, effects):
        self.schedule(*(Frame("EFFECT", p, (e,)) for e in effects))

    def execute(self, p, e):
        s, idx = self.state, self.spec.index
        match e.op:
            case "gain" | "pay" | "gain_income" | "pay_income":
                row = (
                    s.income if e.op in ("gain_income", "pay_income") else s.resources
                )[p]
                paying = e.op in ("pay", "pay_income")
                changes = [
                    (idx["resources"][key], self.amount(p, q))
                    for key, q in e.res.items()
                ]
                if paying and any(row[i] < q for i, q in changes):
                    raise Unavailable("insufficient resources")
                for i, q in changes:
                    row[i] += -q if paying else q
            case "points":
                s.points[p, idx["score_kinds"][e.kind]] += self.quantity(p, e.q)
            case "diamond":
                q = self.quantity(p, e.q)
                if s.diamonds[p] + q < 0:
                    raise Unavailable("insufficient diamonds")
                s.diamonds[p] += q
            case "convert":
                i, j = idx["resources"][e.from_], idx["resources"][e.to]
                cost, gain = e.rate
                if s.resources[p, i] < cost:
                    raise Unavailable("insufficient conversion input")
                s.resources[p, i] -= cost
                s.resources[p, j] += gain
            case "take_disc" | "return_disc":
                if e.op == "return_disc" and not s.discs[p]:
                    raise Unavailable("no disc to return")
                s.discs[p] += 1 if e.op == "take_disc" else -1
            case "draw" | "discard" | "rabbit":
                n = self.amount(p, e.n)
                if e.op == "discard":
                    available = int(s.hand[p].sum())
                    if self.in_payment:
                        available -= self.rules.rounds.hand_floor[s.round - 1]
                        if n > max(0, available) and not e.up_to:
                            raise Unavailable("insufficient hand")
                    n = min(n, max(0, available))
                kind = {"draw": "DRAW", "discard": "DISCARD", "rabbit": "TARGET"}[e.op]
                if n:
                    self.schedule(
                        Frame(
                            kind,
                            p,
                            ("optional",) if e.up_to else (),
                            n,
                            0 if e.up_to else n,
                        )
                    )
            case "place_terrain" | "place_road":
                kinds = tuple(e.types) if e.op == "place_terrain" else ()
                self.schedule(Frame(e.op.upper(), p, kinds, e.max, e.min))
            case "build":
                self.schedule(Frame("BUILD", p, tuple(e.kinds), e.max, e.min or 0))
            case "track":
                n = self.amount(p, e.steps)
                if n:
                    self.schedule(Frame("TRACK", p, (e.track,), n, 0 if e.up_to else n))
            case "allocate_steps":
                tracks = [
                    self.rules.tracks[idx["tracks"][key]]
                    for key in dict.fromkeys(e.tracks)
                ]
                group = e.group
                if isinstance(group, dsl.LowestGroup):
                    totals = {}
                    for track in tracks:
                        totals[track.group] = totals.get(track.group, 0) + int(
                            s.tracks[p, idx["tracks"][track.id]]
                        )
                    lowest = [
                        key
                        for key, total in totals.items()
                        if total == min(totals.values())
                    ]
                    if len(lowest) != 1:
                        if e.unresolved:
                            self.execute(p, e.unresolved)
                        else:
                            self.procedure.special(self, p, e)
                        return
                    group = lowest[0]
                keys = tuple(t.id for t in tracks if t.group == group)
                if not keys:
                    if e.unresolved:
                        self.execute(p, e.unresolved)
                else:
                    self.schedule(Frame("TRACK", p, keys, e.steps, e.steps))
            case "collect":
                self.schedule(Frame("TRIGGER", p, (e.trigger, e.section)))
            case "reveal_blocks":
                self.schedule(*(Frame("REVEAL", p, (key,)) for key in e.decks))
            case "seq":
                self.effects(p, e.effects)
            case "choice":
                self.schedule(
                    Frame(
                        "PAY_CHOICE" if self.in_payment else "CHOICE",
                        p,
                        tuple(enumerate(e.options)),
                        e.pick,
                        e.pick,
                    )
                )
            case "if":
                branch = e.then if self.condition(p, e.cond) else e.else_
                if branch is not None:
                    self.effects(p, [branch])
            case "repeat":
                n = self._repetitions(p, e)
                if n:
                    self.schedule(Frame("REPEAT", p, (e.effect,), n))
            case "modifier":
                if any(
                    f.kind == "END_ABILITY"
                    and f.player == p
                    and f.params[0].trigger == "ongoing"
                    for f in s.stack
                ):
                    return
                values = s.modifiers[p]
                values[e.target] = values.get(e.target, 0) + self.quantity(p, e.delta)
            case (
                "manual"
                | "move_support"
                | "take_tech"
                | "install_card"
                | "industry"
                | "activate_marker"
                | "first_then"
                | "mixed_placement"
                | "optional_repeat"
                | "search_cards"
                | "build_on"
            ):
                self.procedure.special(self, p, e)
            case _:
                self.unresolved(p, e.op, e.op)
