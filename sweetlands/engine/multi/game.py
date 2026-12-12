import numpy as np

from sweetlands.engine.solo.game import BoardGame

from .procedure import MultiProcedure
from .spec import MultiSpec


class MultiGame(BoardGame):
    __slots__ = ()

    def __init__(
        self, ruleset, seed, players=None, *, geometry=None, procedure=None, **options
    ):
        if isinstance(ruleset, MultiSpec):
            spec = ruleset
            if geometry is not None or players not in (None, spec.players):
                raise ValueError(
                    "compiled specification has a different geometry or player count"
                )
        else:
            spec = MultiSpec(ruleset, players, geometry)
        if procedure is not None and options:
            raise ValueError("provide configuration options or a procedure")
        super().__init__(
            spec, seed, spec.players, procedure=procedure or MultiProcedure(**options)
        )

    def _chance_weights(self, frame):
        if frame.kind == "PROCEDURE_CHANCE" and frame.params == ("starter",):
            for p in range(self.players):
                yield ("procedure", "starter", str(p)), 1
        else:
            yield from super()._chance_weights(frame)

    def _options(self, frame):
        if frame.kind != "TURN":
            yield from super()._options(frame)
            return
        if frame.params == ("after",):
            yield ("procedure", "end_turn")
            if (
                self.procedure.free_limit is None
                or frame.free_used < self.procedure.free_limit
            ):
                yield from self._conversion_options(frame.player)
        else:
            yield from super()._options(frame)
        policy = self.spec.policies["milestone_claims"]
        if not policy.repeatable and frame.player in self.state.owners:
            return
        for i in np.flatnonzero(self.state.open_milestones):
            tile = self.rules.milestones[i]
            if self.condition(frame.player, tile.condition):
                yield ("procedure", "claim", tile.id)

    def _take(self, key):
        s = self.state
        frame = s.stack[-1]
        if frame.kind == "PROCEDURE_CHANCE" and frame.params == ("starter",):
            s.stack.pop()
            self.procedure.arrange(self, int(key[-1]))
        elif key[:2] == ("procedure", "claim"):
            i = self.spec.milestones[key[-1]]
            s.owners[i] = frame.player
            s.open_milestones[i] = False
            policy = self.spec.policies["milestone_claims"]
            count = np.count_nonzero(
                s.owners >= 0
                if policy.claim_counter == "table"
                else s.owners == frame.player
            )
            if count >= policy.remove_remaining_after:
                s.open_milestones.fill(False)
        elif key == ("procedure", "end_turn"):
            s.stack.pop()
            self.schedule(self.stage("end_turn"))
        else:
            if key == ("pass",):
                s.pass_order[np.count_nonzero(s.passed)] = frame.player
            super()._take(key)

    def area_cost(self, space, *, modifiers=True):
        costs = super().area_cost(space)
        if not modifiers:
            return costs
        adjusted = []
        for cost in costs:
            if cost.op == "pay":
                values = {}
                for resource, amount in cost.res.items():
                    target = f"space.{space.id}.{resource}_cost"
                    delta = self.modifier(self.state.turn, target)
                    values[resource] = max(
                        0, self.amount(self.state.turn, amount) + delta
                    )
                cost = cost.model_copy(update={"res": values})
            adjusted.append(cost)
        return adjusted

    def copy_targets(self, effect, prepaid=()):
        spec, s = self.spec, self.state
        for key in effect.targets:
            space = self.rules.spaces[spec.index["spaces"][key]]
            if effect.require_revealed and (space.opens_round or 1) > s.round:
                continue
            if effect.require_open_slot and all(
                s.occupancy[spec.slot_index[key, slot.id]] != -1 for slot in space.slots
            ):
                continue
            cost = (
                self.area_cost(space, modifiers=effect.apply_target_modifiers)
                if effect.pay_target_cost
                else []
            )
            bill = [*prepaid, *cost]
            if self.can_pay(s.turn, bill) and super()._space_possible(space, bill):
                yield space, cost

    def _space_possible(self, space, costs=None):
        for effect in space.rewards:
            if effect.op == "copy_space":
                bill = self.area_cost(space) if costs is None else costs
                if next(self.copy_targets(effect, bill), None) is None:
                    return False
        return super()._space_possible(space, costs)

    def execute(self, player, effect):
        if effect.op == "copy_space":
            self.schedule(self.decision("copy", effect))
        else:
            super().execute(player, effect)

    def solo_choices(self, name, *args):
        if name == "support":
            for slot in range(len(self.spec.settings.support)):
                if slot not in self.state.tokens:
                    yield ("support", str(slot))
        elif name == "copy":
            for space, _ in self.copy_targets(args[0]):
                yield ("copy", space.id)
        else:
            yield from super().solo_choices(name, *args)

    def choose_solo(self, params, option):
        player = self.state.turn
        if params[0] == "support":
            slot = int(option[-1])
            self.state.tokens[player] = slot
            self.assign_support(player, slot)
        elif params[0] == "copy":
            space, cost = next(
                pair
                for pair in self.copy_targets(params[1])
                if pair[0].id == option[-1]
            )
            self.schedule(*self.space_rewards(space, space.rewards))
            self._bill(player, cost)
        else:
            super().choose_solo(params, option)

    def entry_cost(self, track):
        policy = self.spec.policies["track_race"]
        if (
            track in self.spec.race_tracks
            and self.state.track_first[track] >= 0
            and not policy.later_pay_entry
        ):
            return ()
        return super().entry_cost(track)

    def claim_track(self, track):
        if track not in self.spec.race_tracks:
            return True
        if self.state.track_first[track] < 0:
            self.state.track_first[track] = self.state.turn
            return True
        return self.spec.policies["track_race"].final_reward_scope == "each_player"

    def observe(self, player):
        result = super().observe(player)
        s = self.state
        for key in (
            *s.table,
            "tokens",
            "support_board",
            "characters",
            "boards",
            "resources",
            "income",
            "diamonds",
            "points",
            "tracks",
            "roads",
            "terrain",
            "buildings",
            "rabbits",
            "tableau",
            "discs",
            "tech_tiles",
            "support_tiles",
            *s.per_seat,
        ):
            result["table_" + key] = getattr(s, key).copy()
        result["hand_sizes"] = s.hand.sum(axis=1)
        result["deck_size"] = int(s.draw_pile.sum())
        return result

    def winners(self):
        if not self.is_terminal():
            raise ValueError("winners require a completed game")
        tiebreak = self.spec.policies["final_ranking"].victory_tiebreak
        ranks = [
            (score, self.quantity(p, tiebreak)) for p, score in enumerate(self.scores())
        ]
        best = max(ranks)
        return tuple(i for i, rank in enumerate(ranks) if rank == best)
