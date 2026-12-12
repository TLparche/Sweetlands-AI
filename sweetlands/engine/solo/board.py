import numpy as np

from sweetlands.engine.state import Frame
from sweetlands.ruleset import dsl

from .procedure import stage


class BoardActions:
    __slots__ = ()

    def position(self, key):
        return int(self.state.tracks[0, self.spec.index["tracks"][key]])

    def industry_icons(self):
        i = self.spec.index["tracks"][self.spec.settings.industry]
        return sum(
            level.icons or 0
            for position in (self.state.tracks[0, i], self.state.second[i])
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

    def available_slots(self, row):
        i = self.spec.index["buildings"][row.building]
        supply = self.rules.buildings[i].supply
        if (
            supply is not None
            and np.count_nonzero(self.state.buildings[0] == i) >= supply
        ):
            return []
        result = [
            slot
            for slot in row.slots
            if not self.state.row_taken[self.spec.row_slots[row.building, slot.id]]
        ]
        return result if row.pick == "any" else result[:1]

    def _row(self, kind):
        return self.spec.rows[self.state.boards[0]][kind]

    def _costs(self, row, slot, space):
        if space is None and not self.procedure.pay_bonus_build:
            return []
        cfg = self.spec.settings
        adjustments = {
            cfg.wood: self.modifier(0, "build.wood_cost"),
            cfg.iron: self.modifier(0, "build.iron_cost"),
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
                    k: max(0, self.amount(0, q) + adjustments.get(k, 0))
                    for k, q in e.res.items()
                }
                result.append(dsl.Resources(op="pay", res=res))
            else:
                result.append(e)
        if fees and self.procedure.surcharge_each:
            result.append(dsl.Resources(op="pay", res=fees))
        return result

    def _slots_for(self, kind, space):
        row = self._row(kind)
        if not self.condition(0, row.requires):
            return []
        return [
            slot
            for slot in self.available_slots(row)
            if self.can_pay(0, self._costs(row, slot, space))
        ]

    def marker_options(self, key):
        spec, s = self.spec, self.state
        i = spec.index["tracks"][key]
        track = self.rules.tracks[i]
        for m, pos in enumerate((s.tracks[0, i], s.second[i])):
            if pos < 0:
                continue
            if pos == spec.track_limit[i]:
                if track.overflow:
                    yield m
                continue
            level = spec.levels[i].get(int(pos) + 1)
            if level and not self.condition(0, level.gate):
                continue
            if pos + 1 != spec.track_limit[i] or self.can_pay(
                0, track.final_entry_cost
            ):
                yield m

    def _construct(self, k, h, space, slot):
        s, spec = self.state, self.spec
        row = self._row(k)
        cost = self._costs(row, slot, space)
        site = spec.hexes[h]
        s.row_taken[spec.row_slots[k, slot.id]] = True
        s.buildings[0, site] = spec.index["buildings"][k]
        insert = len(s.stack)
        while insert and s.stack[insert - 1].kind == "BUILD":
            insert -= 1
        while (
            insert
            and s.stack[insert - 1].kind == "PROCEDURE"
            and s.stack[insert - 1].params[0][0] == "row_rewards"
        ):
            insert -= 1
        s.stack.insert(insert, stage("row_rewards", k, slot.id))
        self.schedule(
            *(
                Frame("ABILITY", 0, (a,))
                for a in self.rules.buildings[spec.index["buildings"][k]].abilities
                if a.trigger == "immediate"
            ),
            Frame("TRIGGER", 0, ("on:build",)),
        )
        self.effects(0, self._face_rewards(site))
        self._bill(0, cost)

    def _face_rewards(self, h):
        if h in self.spec.capitals:
            return self.spec.side.capital_rewards or []
        return self.spec.settings.faces[self.state.face[h]].rewards

    def flip_rewards(self, h):
        s, spec = self.state, self.spec
        if (
            s.face[h] < 0
            or s.flipped[h]
            or not any(s.roads[0, e] for e in spec.incident[h])
        ):
            return ()
        s.flipped[h] = True
        if (
            self.procedure.special_on_placement
            and s.terrain[0, h] in spec.special_terrain
        ):
            return ()
        return self._face_rewards(h)

    def _terrain(self, h, t, i):
        s, spec = self.state, self.spec
        site = spec.hexes[h]
        s.face[site] = i
        s.terrain[0, site] = spec.index["terrain_types"][t]
        self.continue_solo("zones")
        self.effects(0, self.flip_rewards(site))
        self.effects(0, spec.tiles[site].bonus)
        if (
            self.procedure.special_on_placement
            and s.terrain[0, site] in spec.special_terrain
        ):
            self.effects(0, self._face_rewards(site))

    def _move_marker(self, k, m):
        spec, s = self.spec, self.state
        i = spec.index["tracks"][k]
        marker = s.tracks[0] if m == 0 else s.second
        pos = int(marker[i])
        t = self.rules.tracks[i]
        if pos == spec.track_limit[i]:
            self.effects(0, t.overflow)
            return
        marker[i] += 1
        level = spec.levels[i].get(pos + 1)
        if level and level.marker in (None, m):
            self.effects(0, level.rewards)
        if pos + 1 == spec.track_limit[i]:
            self._bill(0, t.final_entry_cost)
