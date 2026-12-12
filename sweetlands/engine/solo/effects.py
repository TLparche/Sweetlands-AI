import numpy as np

from sweetlands.engine.state import Frame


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
                self.schedule(*(self.stage("rabbit", e.up_to) for _ in range(n)))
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
        p = self.state.turn
        s, spec = self.state, self.spec
        match name:
            case "played":
                i = args[0]
                s.tableau[p, i] += 1
                self.schedule(
                    Frame("TRIGGER", p, ("on:play_card",)),
                    self.stage("offer_install", i, False),
                )
                self.card_abilities(i, "immediate")
            case "offer_install":
                i, free = args
                if list(self.install_groups(i, free)):
                    self.schedule(self.decision("install", i, free))
            case "card_row":
                s.personal.eligible[:] = s.personal.flipped
            case "restore_sites":
                s.personal.eligible[:] = args[0]
            case "build_space":
                effect, space = args
                self.schedule(
                    Frame(
                        "BUILD",
                        p,
                        (space, getattr(effect, "terrain", None), *effect.kinds),
                        effect.max,
                        effect.min or 0,
                    )
                )
            case "place_building":
                self._place_building(*args)
            case "row_rewards":
                k, slot = args
                self.effects(
                    p, next(t for t in self._row(k).slots if t.id == slot).rewards
                )
            case "zones":
                n = 0
                for i, (cells, edges) in enumerate(spec.draw_zones):
                    if (
                        not s.personal.active_zones[i]
                        and any(s.personal.face[h] >= 0 for h in cells)
                        and any(s.roads[p, e] for e in edges)
                    ):
                        s.personal.active_zones[i] = True
                        n += 1
                if n:
                    self.schedule(Frame("DRAW", p, remaining=n))
            case "rabbit":
                if int(s.rabbits[p].sum()) >= len(spec.settings.rabbits):
                    rewards = spec.settings.rabbit_overflow
                    if self.procedure.rabbit_points is not None:
                        rewards = [
                            e.model_copy(update={"q": self.procedure.rabbit_points})
                            if e.op == "points"
                            else e
                            for e in rewards
                        ]
                    self.effects(p, rewards)
                elif any(
                    self.procedure.placement_allowed(self, p, "target", i, None)
                    for i in spec.hexes.values()
                ):
                    self.schedule(Frame("TARGET", p, minimum=int(not args[0])))
            case "open_industry":
                if args[0] is None:
                    self.schedule(self.decision("industry"))
                else:
                    self.schedule(self.stage("industry", args[0]))
            case "industry_end":
                return
            case "industry":
                group = args[0]
                frames = [
                    Frame("TRIGGER", p, ("on:industry_" + group, "personal_boards"))
                ]
                frames.extend(
                    self.stage("card_bonus", int(i))
                    for i in self.installed_in_order(group)
                )
                frames.append(Frame("TRIGGER", p, ("on:industry_bonus", "tech_tiles")))
                self.schedule(*frames, self.stage("industry_end"))
            case "card_bonus":
                self.card_abilities(args[0], "on:industry_bonus")
            case "offer_repeat":
                effect, left = args
                if left and self.can_pay(p, effect.cost):
                    self.schedule(self.decision("repeat", effect, left))
            case _:
                raise ValueError(f"unknown solo stage {name}")

    def installed_in_order(self, group):
        for p, kind, card in self.state.log:
            if p == self.state.turn and kind == "install." + group:
                yield self.spec.index["cards"][card]

    def card_abilities(self, i, trigger):
        p = self.state.turn
        card = self.rules.cards[i]
        abilities = [a for a in card.abilities if a.trigger == trigger]
        if self.procedure.card_effects == "skip":
            if abilities:
                self.state.log.append((p, "skip." + trigger, card.id))
        elif trigger == "immediate" and len(abilities) > 1:
            self.schedule(
                self.decision("ability_order", tuple(enumerate(abilities))),
                self.stage("restore_sites", tuple(self.state.personal.eligible.tolist())),
            )
        else:
            self.schedule(*(Frame("ABILITY", p, (a,)) for a in abilities))

    def install_groups(self, i, free):
        p = self.state.turn
        spec, s = self.spec, self.state
        if any(a.trigger == "pass" for a in self.rules.cards[i].abilities):
            return
        cost = max(
            0, spec.settings.install_price + self.modifier(p, "automate.diamond_cost")
        )
        if s.personal.installed[i] >= 0 or (not free and s.diamonds[p] < cost):
            return
        color = self.rules.cards[i].color
        for j, g in enumerate(spec.groups):
            if color in (spec.settings.columns[g], spec.settings.wild):
                cap = spec.settings.capacity + s.modifiers[p].get(
                    "automation.capacity." + g, 0
                )
                if np.count_nonzero(s.personal.installed == j) < cap:
                    yield g

    def special_effect(self, e):
        p = self.state.turn
        s, spec = self.state, self.spec
        match e.op:
            case "optional_repeat":
                self.schedule(self.stage("offer_repeat", e, self.amount(p, e.max)))
            case "search_cards":
                self.search_next(e, e.n, ())
            case "mixed_placement":
                self.schedule(self.decision("mixed", e, e.terrain.max, e.road.max))
            case "move_support":
                if s.passed[p] and s.round == self.rules.rounds.count:
                    return
                if e.actor == "player":
                    self.schedule(self.decision("support"))
                else:
                    s.tokens[1] = s.tokens[2]
                    s.personal.pass_icons[0] = s.personal.pass_icons[1]
            case "take_tech":
                if any(
                    t.enabled and not s.tech_tiles[p, i]
                    for i, t in enumerate(self.rules.tech_tiles)
                ):
                    self.schedule(self.decision("tech"))
            case "industry":
                queued = self.stage("open_industry", e.group)
                end = self.stage("industry_end")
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
                n = s.modifiers[p].get(e.key, 0)
                s.modifiers[p][e.key] = n + 1
                self.effects(p, e.later if n else e.first)
            case "activate_marker":
                i = spec.index["tracks"][e.track]
                s.personal.second[i] = max(s.personal.second[i], 0)
            case "allocate_steps":
                groups = {}
                for k in e.tracks:
                    t = self.rules.tracks[spec.index["tracks"][k]]
                    groups[t.group] = groups.get(t.group, 0) + self.position(k)
                tied = tuple(
                    sorted(g for g, n in groups.items() if n == min(groups.values()))
                )
                if self.procedure.choose_tied_group:
                    self.schedule(
                        self.decision("allocate", tied, tuple(e.tracks), e.steps)
                    )
                else:
                    self.schedule(
                        Frame(
                            "TRACK",
                            p,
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
                    self.schedule(self.decision("from_hand"))
            case _:
                self.unresolved(p, e.op, getattr(e, "note_ref", e.op))

    def solo_choices(self, name, *args):
        p = self.state.turn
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
                self._targets(Frame("PLACE_TERRAIN", p, tuple(e.terrain.types))), None
            ):
                yield ("mixed", "terrain")
            if roads and next(self._targets(Frame("PLACE_ROAD", p)), None):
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
                if t.enabled and not s.tech_tiles[p, i]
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
            and s.hand[p].sum() > self.rules.rounds.hand_floor[s.round - 1]
        ):
            yield from (
                ("from_hand", self.rules.cards[i].id)
                for i in np.flatnonzero(s.hand[p])
                if any(self.install_groups(i, True))
            )

    def choose_solo(self, params, option):
        p = self.state.turn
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
                s.hand[p, i] += 1
                self.search_next(effect, left - 1, ())
            case "repeat":
                effect, left = args
                if value == "accept":
                    self.schedule(
                        Frame("EFFECT", p, (effect.effect,)),
                        self.stage("offer_repeat", effect, left - 1),
                    )
                    self._bill(p, effect.cost)
            case "ability_order":
                entries = args[0]
                selected = int(value)
                remaining = tuple((i, a) for i, a in entries if i != selected)
                self.schedule(
                    Frame("ABILITY", p, (dict(entries)[selected],)),
                    self.stage("card_row"),
                    self.decision("ability_order", remaining)
                    if len(remaining) > 1
                    else Frame("ABILITY", p, (remaining[0][1],)),
                )
            case "mixed":
                e, tiles, roads = args
                if value != "decline":
                    tile = value == "terrain"
                    if tiles + roads > 1:
                        self.schedule(
                            self.decision(
                                "mixed", e, tiles - int(tile), roads - int(not tile)
                            )
                        )
                    self.schedule(
                        Frame(
                            "PLACE_TERRAIN" if tile else "PLACE_ROAD",
                            p,
                            tuple(e.terrain.types) if tile else (),
                            1,
                            1,
                        )
                    )
            case "support":
                i = int(value)
                s.tokens[2], s.tokens[0] = s.tokens[0], i
                self.assign_support(p, i)
            case "tech":
                i = spec.index["tech_tiles"][value]
                s.tech_tiles[p, i] = 1
                self.schedule(
                    *(
                        Frame("ABILITY", p, (a,))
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
                self.schedule(Frame("TRACK", p, keys, n, n))
            case "industry":
                self.schedule(self.stage("industry", value))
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
                s.hand[p, i] -= 1
                s.tableau[p, i] += 1
                self.schedule(self.decision("install", i, True))
                if self.procedure.direct_install_is_play:
                    self.schedule(Frame("TRIGGER", p, ("on:play_card",)))
            case "install":
                if value != "decline":
                    i, free = args
                    if not free:
                        s.diamonds[p] -= max(
                            0,
                            spec.settings.install_price
                            + self.modifier(p, "automate.diamond_cost"),
                        )
                    s.personal.installed[i] = spec.groups.index(value)
                    s.log.append((p, "install." + value, self.rules.cards[i].id))

    def assign_support(self, player, slot):
        s = self.state
        groups = self.spec.settings.support
        offset = sum(map(len, groups[:slot]))
        s.support_tiles[player].fill(0)
        for tile in s.support_board[offset : offset + len(groups[slot])]:
            s.support_tiles[player, tile] += 1
