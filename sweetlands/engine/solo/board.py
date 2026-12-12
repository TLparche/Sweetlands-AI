import numpy as np

from sweetlands.engine.state import Frame
from sweetlands.ruleset import dsl


class BoardActions:
    __slots__ = ()

    def position(self, key, player=None):
        p = self.state.turn if player is None else player
        return int(self.state.tracks[p, self.spec.index["tracks"][key]])

    def industry_icons(self, player=None):
        p = self.state.turn if player is None else player
        i = self.spec.index["tracks"][self.spec.settings.industry]
        return sum(
            level.icons or 0
            for position in (self.state.tracks[p, i], self.state.board_for(p).second[i])
            for n, level in self.spec.levels[i].items()
            if n <= position
        )

    def components(self, cells):
        remaining = set(cells)
        while remaining:
            start = remaining.pop()
            component, queue = {start}, [start]
            while queue:
                found = self.spec.neighbors[queue.pop()] & remaining
                remaining -= found
                component.update(found)
                queue.extend(found)
            yield component

    def face_options(self, terrain):
        s, spec = self.state, self.spec
        if (
            spec.index["terrain_types"][terrain] in spec.special_terrain
            and not self.procedure.finite_special_supply
        ):
            return spec.faces[terrain]
        return [
            i
            for i in spec.faces[terrain]
            if spec.settings.faces[i].supply is None
            or np.count_nonzero(s.face == i) < spec.settings.faces[i].supply
        ]

    def available_slots(self, row, player=None):
        p = self.state.turn if player is None else player
        i = self.spec.index["buildings"][row.building]
        supply = self.rules.buildings[i].supply
        if (
            supply is not None
            and np.count_nonzero(self.state.buildings[p] == i)
            + sum(kind == row.building for kind, _ in self.reserved_builds(p))
            >= supply
        ):
            return []
        result = [
            slot
            for slot in row.slots
            if not self.state.board_for(p).row_taken[
                self.spec.row_slots[row.building, slot.id]
            ]
        ]
        return result if row.pick == "any" else result[:1]

    def _row(self, kind):
        return self.spec.rows[self.state.boards[self.state.turn]][kind]

    def reserved_builds(self, player):
        for frame in self.state.stack:
            if frame.player == player and frame.kind == "PROCEDURE":
                stage = frame.params[0]
                if stage[0] == "place_building":
                    yield stage[1], stage[2]

    def _costs(self, row, slot, space):
        p = self.state.turn
        if space is None and not self.procedure.pay_bonus_build:
            return []
        cfg = self.spec.settings
        adjustments = {
            cfg.wood: self.modifier(p, "build.wood_cost"),
            cfg.iron: self.modifier(p, "build.iron_cost"),
        }
        fees = (
            self.rules.spaces[self.spec.index["spaces"][space]].build_surcharge
            if space is not None
            else None
        )
        result = []
        building = self.rules.buildings[self.spec.index["buildings"][row.building]]
        for e in slot.cost if building.row_cost else building.cost or ():
            if e.op == "pay":
                res = {
                    k: max(0, self.amount(p, q) + adjustments.get(k, 0))
                    for k, q in e.res.items()
                }
                result.append(dsl.Resources(op="pay", res=res))
            else:
                result.append(e)
        if fees and self.procedure.surcharge_each:
            result.append(dsl.Resources(op="pay", res=fees))
        return result

    def _slots_for(self, kind, space):
        p = self.state.turn
        row = self._row(kind)
        if not self.condition(p, row.requires):
            return []
        return [
            slot
            for slot in self.available_slots(row)
            if self.can_pay(p, self._costs(row, slot, space))
        ]

    def marker_options(self, key):
        p = self.state.turn
        spec, s = self.spec, self.state
        i = spec.index["tracks"][key]
        track = self.rules.tracks[i]
        for m, pos in enumerate((s.tracks[p, i], s.personal.second[i])):
            if pos < 0:
                continue
            if pos == spec.track_limit[i]:
                if track.overflow:
                    yield m
                continue
            level = spec.levels[i].get(int(pos) + 1)
            if level and not self.condition(p, level.gate):
                continue
            if pos + 1 != spec.track_limit[i] or self.can_pay(p, self.entry_cost(i)):
                yield m

    def _construct(self, k, h, space, slot):
        p = self.state.turn
        s, spec = self.state, self.spec
        row = self._row(k)
        cost = self._costs(row, slot, space)
        s.personal.row_taken[spec.row_slots[k, slot.id]] = True
        insert = len(s.stack)
        while insert and s.stack[insert - 1].kind == "BUILD":
            insert -= 1
        while (
            insert
            and s.stack[insert - 1].kind == "PROCEDURE"
            and s.stack[insert - 1].params[0][0] == "place_building"
        ):
            insert -= 1
        s.stack.insert(insert, self.stage("place_building", k, h))
        while (
            insert
            and s.stack[insert - 1].kind == "PROCEDURE"
            and s.stack[insert - 1].params[0][0] == "row_rewards"
        ):
            insert -= 1
        s.stack.insert(insert, self.stage("row_rewards", k, slot.id))
        self._bill(p, cost)

    def _place_building(self, k, h):
        p, spec = self.state.turn, self.spec
        site = spec.hexes[h]
        self.state.buildings[p, site] = spec.index["buildings"][k]
        self.schedule(
            *(
                Frame("ABILITY", p, (a,))
                for a in self.rules.buildings[spec.index["buildings"][k]].abilities
                if a.trigger == "immediate"
            ),
            Frame("TRIGGER", p, ("on:build",)),
        )
        self.effects(p, self._face_rewards(site))

    def _face_rewards(self, h):
        if h in self.spec.capitals:
            return self.spec.side.capital_rewards or []
        return self.spec.settings.faces[self.state.personal.face[h]].rewards

    def flip_rewards(self, h):
        p = self.state.turn
        s, spec = self.state, self.spec
        if (
            s.personal.face[h] < 0
            or s.personal.flipped[h]
            or not any(s.roads[p, e] for e in spec.incident[h])
        ):
            return ()
        s.personal.flipped[h] = True
        if (
            self.procedure.special_on_placement
            and s.terrain[p, h] in spec.special_terrain
        ):
            return ()
        return self._face_rewards(h)

    def _terrain(self, h, t, i):
        p = self.state.turn
        s, spec = self.state, self.spec
        site = spec.hexes[h]
        s.personal.face[site] = i
        s.terrain[p, site] = spec.index["terrain_types"][t]
        self.continue_solo("zones")
        self.effects(p, self.flip_rewards(site))
        self.effects(p, spec.tiles[site].bonus)
        if (
            self.procedure.special_on_placement
            and s.terrain[p, site] in spec.special_terrain
        ):
            self.effects(p, self._face_rewards(site))

    def _move_marker(self, k, m):
        p = self.state.turn
        spec, s = self.spec, self.state
        i = spec.index["tracks"][k]
        marker = s.tracks[p] if m == 0 else s.personal.second
        pos = int(marker[i])
        t = self.rules.tracks[i]
        if pos == spec.track_limit[i]:
            self.effects(p, t.overflow)
            return
        marker[i] += 1
        level = spec.levels[i].get(pos + 1)
        final = pos + 1 == spec.track_limit[i]
        cost = self.entry_cost(i) if final else ()
        reward = self.claim_track(i) if final else True
        if reward and level and level.marker in (None, m):
            self.effects(p, level.rewards)
        self._bill(p, cost)

    def entry_cost(self, track):
        return self.rules.tracks[track].final_entry_cost

    def claim_track(self, track):
        return True
