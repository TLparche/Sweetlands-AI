import numpy as np

from sweetlands.engine.state import Frame

from .procedure import decision, stage


class SoloEffects:
    __slots__ = ()

    def execute(self, p, e):
        if (
            e.op == "collect"
            and e.section == "cards"
            and self.procedure.card_effects == "skip"
        ):
            for i in np.flatnonzero(self.state.tableau[p]):
                self.card_abilities(i, e.trigger)
        elif e.op in ("build", "build_on"):
            self.schedule(
                Frame(
                    "BUILD",
                    p,
                    (None, getattr(e, "terrain", None), *e.kinds),
                    e.max,
                    e.min or 0,
                )
            )
        elif e.op == "rabbit":
            n = self.amount(p, e.n)
            if n:
                self.schedule(*(stage("rabbit", e.up_to) for _ in range(n)))
        elif e.op == "discard" and not self.in_payment:
            left = max(
                0,
                int(self.state.hand[p].sum())
                - self.rules.rounds.hand_floor[self.state.round - 1],
            )
            n = min(self.amount(p, e.n), left)
            if n:
                self.schedule(
                    Frame("DISCARD", p, remaining=n, minimum=0 if e.up_to else n)
                )
        else:
            super().execute(p, e)
            if e.op == "gain_income" and self.procedure.income_cap is not None:
                np.minimum(
                    self.state.income, self.procedure.income_cap, out=self.state.income
                )

    def continue_solo(self, name, *args):
        s, spec = self.state, self.spec
        match name:
            case "played":
                i = args[0]
                s.tableau[0, i] += 1
                self.schedule(
                    Frame("TRIGGER", 0, ("on:play_card",)),
                    stage("offer_install", i, False),
                )
                self.card_abilities(i, "immediate")
            case "offer_install":
                i, free = args
                if list(self.install_groups(i, free)):
                    self.schedule(decision("install", i, free))
            case "build_space":
                effect, space = args
                self.schedule(
                    Frame(
                        "BUILD",
                        0,
                        (space, getattr(effect, "terrain", None), *effect.kinds),
                        effect.max,
                        effect.min or 0,
                    )
                )
            case "row_rewards":
                k, slot = args
                self.effects(
                    0, next(t for t in self._row(k).slots if t.id == slot).rewards
                )
            case "zones":
                n = 0
                for i, (cells, edges) in enumerate(spec.draw_zones):
                    if (
                        not s.active_zones[i]
                        and any(s.face[h] >= 0 for h in cells)
                        and any(s.roads[0, e] for e in edges)
                    ):
                        s.active_zones[i] = True
                        n += 1
                if n:
                    self.schedule(Frame("DRAW", 0, remaining=n))
            case "rabbit":
                if int(s.rabbits.sum()) >= len(spec.settings.rabbits):
                    rewards = spec.settings.rabbit_overflow
                    if self.procedure.rabbit_points is not None:
                        rewards = [
                            e.model_copy(update={"q": self.procedure.rabbit_points})
                            if e.op == "points"
                            else e
                            for e in rewards
                        ]
                    self.effects(0, rewards)
                elif any(
                    self.procedure.placement_allowed(self, 0, "target", i, None)
                    for i in spec.hexes.values()
                ):
                    self.schedule(Frame("TARGET", 0, minimum=int(not args[0])))
            case "open_industry":
                if args[0] is None:
                    self.schedule(decision("industry"))
                else:
                    self.schedule(stage("industry", args[0]))
            case "industry_end":
                return
            case "industry":
                group = args[0]
                frames = [
                    Frame("TRIGGER", 0, ("on:industry_" + group, "personal_boards"))
                ]
                frames.extend(
                    stage("card_bonus", int(i)) for i in self.installed_in_order(group)
                )
                frames.append(Frame("TRIGGER", 0, ("on:industry_bonus", "tech_tiles")))
                self.schedule(*frames, stage("industry_end"))
            case "card_bonus":
                self.card_abilities(args[0], "on:industry_bonus")
            case "offer_repeat":
                effect, left = args
                if left and self.can_pay(0, effect.cost):
                    self.schedule(decision("repeat", effect, left))
            case _:
                raise ValueError(f"unknown solo stage {name}")

    def installed_in_order(self, group):
        for p, kind, card in self.state.log:
            if p == 0 and kind == "install." + group:
                yield self.spec.index["cards"][card]

    def card_abilities(self, i, trigger):
        card = self.rules.cards[i]
        abilities = [a for a in card.abilities if a.trigger == trigger]
        if self.procedure.card_effects == "skip":
            if abilities:
                self.state.log.append((0, "skip." + trigger, card.id))
        elif trigger == "immediate" and len(abilities) > 1:
            self.schedule(decision("ability_order", tuple(enumerate(abilities))))
        else:
            self.schedule(*(Frame("ABILITY", 0, (a,)) for a in abilities))

    def install_groups(self, i, free):
        spec, s = self.spec, self.state
        if any(a.trigger == "pass" for a in self.rules.cards[i].abilities):
            return
        cost = max(
            0, spec.settings.install_price + self.modifier(0, "automate.diamond_cost")
        )
        if s.installed[i] >= 0 or (not free and s.diamonds[0] < cost):
            return
        color = self.rules.cards[i].color
        for j, g in enumerate(spec.groups):
            if color in (spec.settings.columns[g], spec.settings.wild):
                cap = spec.settings.capacity + s.modifiers[0].get(
                    "automation.capacity." + g, 0
                )
                if np.count_nonzero(s.installed == j) < cap:
                    yield g

    def special_effect(self, e):
        s, spec = self.state, self.spec
        match e.op:
            case "optional_repeat":
                self.schedule(stage("offer_repeat", e, self.amount(0, e.max)))
            case "search_cards":
                self.search_next(e, e.n, ())
            case "mixed_placement":
                self.schedule(decision("mixed", e, e.terrain.max, e.road.max))
            case "move_support":
                if s.passed[0] and s.round == self.rules.rounds.count:
                    return
                if e.actor == "player":
                    self.schedule(decision("support"))
                else:
                    s.tokens[1] = s.tokens[2]
                    s.pass_icons[0] = s.pass_icons[1]
            case "take_tech":
                if any(
                    t.enabled and not s.tech_tiles[0, i]
                    for i, t in enumerate(self.rules.tech_tiles)
                ):
                    self.schedule(decision("tech"))
            case "industry":
                queued = stage("open_industry", e.group)
                end = stage("industry_end")
                if end not in s.stack:
                    self.schedule(queued)
                else:
                    i = s.stack.index(end)
                    while (
                        i
                        and s.stack[i - 1].kind == "PROCEDURE"
                        and s.stack[i - 1].params[0][0] == "open_industry"
                    ):
                        i -= 1
                    s.stack.insert(i, queued)
            case "first_then":
                n = s.modifiers[0].get(e.key, 0)
                s.modifiers[0][e.key] = n + 1
                self.effects(0, e.later if n else e.first)
            case "activate_marker":
                i = spec.index["tracks"][e.track]
                s.second[i] = max(s.second[i], 0)
            case "allocate_steps":
                groups = {}
                for k in e.tracks:
                    t = self.rules.tracks[spec.index["tracks"][k]]
                    groups[t.group] = groups.get(t.group, 0) + self.position(k)
                tied = tuple(
                    sorted(g for g, n in groups.items() if n == min(groups.values()))
                )
                if self.procedure.choose_tied_group:
                    self.schedule(decision("allocate", tied, tuple(e.tracks), e.steps))
                else:
                    self.schedule(
                        Frame(
                            "TRACK",
                            0,
                            tuple(
                                k
                                for k in e.tracks
                                if self.rules.tracks[spec.index["tracks"][k]].group
                                in tied
                            ),
                            e.steps,
                            e.steps,
                        )
                    )
            case "install_card":
                if any(self.solo_choices("from_hand")):
                    self.schedule(decision("from_hand"))
            case _:
                self.unresolved(0, e.op, getattr(e, "note_ref", e.op))

    def solo_choices(self, name, *args):
        spec, s = self.spec, self.state
        if name == "search":
            yield from (
                ("search", self.rules.cards[i].id) for i in self.search_matches(args[0])
            )
        elif name == "repeat":
            yield ("accept",)
            yield ("decline",)
        elif name == "ability_order":
            yield from (("ability", str(i)) for i, _ in args[0])
        elif name == "mixed":
            e, tiles, roads = args
            if tiles and next(
                self._targets(Frame("PLACE_TERRAIN", 0, tuple(e.terrain.types))), None
            ):
                yield ("mixed", "terrain")
            if roads and next(self._targets(Frame("PLACE_ROAD", 0)), None):
                yield ("mixed", "road")
            if (
                tiles <= e.terrain.max - e.terrain.min
                and roads <= e.road.max - e.road.min
            ):
                yield ("decline",)
        elif name == "support":
            yield from (
                ("support", str(i))
                for i in range(len(spec.settings.support))
                if i not in s.tokens[:2]
            )
        elif name == "tech":
            yield from (
                ("tech", t.id)
                for i, t in enumerate(self.rules.tech_tiles)
                if t.enabled and not s.tech_tiles[0, i]
            )
        elif name in ("allocate", "industry"):
            yield from (
                ("group", g) for g in (args[0] if name == "allocate" else spec.groups)
            )
        elif name == "face":
            yield from (("face", str(i)) for i in self.face_options(args[1]))
        elif name == "row":
            yield from (("row", slot.id) for slot in self._slots_for(args[0], args[2]))
        elif name == "marker":
            yield from (("marker", str(m)) for m in self.marker_options(args[0]))
        elif name == "install":
            if not args[1]:
                yield ("decline",)
            yield from (("install", g) for g in self.install_groups(*args))
        elif (
            name == "from_hand"
            and s.hand[0].sum() > self.rules.rounds.hand_floor[s.round - 1]
        ):
            yield from (
                ("from_hand", self.rules.cards[i].id)
                for i in np.flatnonzero(s.hand[0])
                if any(self.install_groups(i, True))
            )

    def choose_solo(self, params, option):
        name, *args = params
        s, spec = self.state, self.spec
        value = option[-1]
        match name:
            case "search":
                effect, left = args
                i = spec.index["cards"][value]
                if s.deck_top[0] == i:
                    s.deck_top[0] = -1
                s.draw_pile[i] -= 1
                s.hand[0, i] += 1
                self.search_next(effect, left - 1, ())
            case "repeat":
                effect, left = args
                if value == "accept":
                    self.schedule(
                        Frame("EFFECT", 0, (effect.effect,)),
                        stage("offer_repeat", effect, left - 1),
                    )
                    self._bill(0, effect.cost)
            case "ability_order":
                entries = args[0]
                selected = int(value)
                remaining = tuple((i, a) for i, a in entries if i != selected)
                self.schedule(
                    Frame("ABILITY", 0, (dict(entries)[selected],)),
                    decision("ability_order", remaining)
                    if len(remaining) > 1
                    else Frame("ABILITY", 0, (remaining[0][1],)),
                )
            case "mixed":
                e, tiles, roads = args
                if value != "decline":
                    tile = value == "terrain"
                    if tiles + roads > 1:
                        self.schedule(
                            decision(
                                "mixed", e, tiles - int(tile), roads - int(not tile)
                            )
                        )
                    self.schedule(
                        Frame(
                            "PLACE_TERRAIN" if tile else "PLACE_ROAD",
                            0,
                            tuple(e.terrain.types) if tile else (),
                            1,
                            1,
                        )
                    )
            case "support":
                i = int(value)
                s.tokens[2], s.tokens[0] = s.tokens[0], i
                offset = sum(map(len, spec.settings.support[:i]))
                s.support_tiles.fill(0)
                for t in s.support_board[
                    offset : offset + len(spec.settings.support[i])
                ]:
                    s.support_tiles[0, t] += 1
            case "tech":
                i = spec.index["tech_tiles"][value]
                s.tech_tiles[0, i] = 1
                self.schedule(
                    *(
                        Frame("ABILITY", 0, (a,))
                        for a in self.rules.tech_tiles[i].abilities
                        if a.trigger == "immediate"
                    )
                )
            case "allocate":
                _, tracks, n = args
                keys = tuple(
                    k
                    for k in tracks
                    if self.rules.tracks[spec.index["tracks"][k]].group == value
                )
                self.schedule(Frame("TRACK", 0, keys, n, n))
            case "industry":
                self.schedule(stage("industry", value))
            case "face":
                self._terrain(*args, int(value))
            case "row":
                k, h, space = args
                self._construct(
                    k,
                    h,
                    space,
                    next(
                        slot for slot in self._slots_for(k, space) if slot.id == value
                    ),
                )
            case "marker":
                self._move_marker(args[0], int(value))
            case "from_hand":
                i = spec.index["cards"][value]
                s.hand[0, i] -= 1
                s.tableau[0, i] += 1
                self.schedule(decision("install", i, True))
                if self.procedure.direct_install_is_play:
                    self.schedule(Frame("TRIGGER", 0, ("on:play_card",)))
            case "install":
                if value != "decline":
                    i, free = args
                    if not free:
                        s.diamonds[0] -= max(
                            0,
                            spec.settings.install_price
                            + self.modifier(0, "automate.diamond_cost"),
                        )
                    s.installed[i] = spec.groups.index(value)
                    s.log.append((0, "install." + value, self.rules.cards[i].id))
