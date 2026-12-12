from dataclasses import dataclass

import numpy as np

from sweetlands.engine.solo.procedure import BoardProcedure, decision, stage
from sweetlands.engine.state import Frame

from .scoring import finish_tiles
from .spec import MultiState


@dataclass(frozen=True, slots=True)
class MultiProcedure(BoardProcedure):
    characters: tuple[str, ...] = ()
    starting_player: int | None = None
    use_pass_order: bool | None = None
    allow_duplicate_characters: bool = False
    neutral_ties: str = "shared"

    def make_state(self, spec, players, seed):
        if self.starting_player is not None and not 0 <= self.starting_player < players:
            raise ValueError("starting player outside table")
        if self.neutral_ties not in ("shared", "neutral_first", "player_first"):
            raise ValueError("unknown neutral tie policy")
        if self.card_effects not in ("apply", "skip"):
            raise ValueError("unknown card effects mode")
        return MultiState(spec, players, seed)

    def start(self, game):
        spec, s = game.spec, game.state
        ids = list(spec.index["characters"])
        if not ids or (len(ids) < game.players and not self.allow_duplicate_characters):
            raise ValueError(
                "too few distinct characters for the requested player count"
            )
        chars = self.characters or tuple(ids[i % len(ids)] for i in range(game.players))
        if len(chars) != game.players or any(k not in ids for k in chars):
            raise ValueError("specify a known character for every seat")
        if not self.allow_duplicate_characters and len(set(chars)) != len(chars):
            raise ValueError("duplicate characters require allow_duplicate_characters")
        for player, key in enumerate(chars):
            self.seat_character(game, player, key)
        self.draw_support(game)
        for i in s.rng.choice(
            len(spec.pairs), spec.setup.milestone_draws, replace=False
        ):
            s.open_milestones[s.rng.choice(spec.pairs[i])] = True
        chosen = s.rng.choice(len(s.final_tiles), spec.setup.final_draws, replace=False)
        s.final_tiles[chosen] = True
        if self.starting_player is None:
            game.schedule(Frame("PROCEDURE_CHANCE", 0, ("starter",)))
        else:
            self.arrange(game, self.starting_player)

    def clockwise(self, game, starter):
        step = 1 if game.spec.policies["turn_order"].direction == "clockwise" else -1
        return [(starter + step * i) % game.players for i in range(game.players)]

    def arrange(self, game, starter):
        s, spec = game.state, game.spec
        s.order[:] = self.clockwise(game, starter)
        personal = spec.policies["personal_setup"]
        first = starter - int(personal.start == "right_of_starter")
        step = -1 if personal.direction == "counterclockwise" else 1
        seats = [(first + step * i) % game.players for i in range(game.players)]
        if spec.policies["support_placement"].initial_order == "turn_order":
            seats = s.order.tolist()
        game.schedule(
            *(stage("setup_support", player=p) for p in seats), stage("begin")
        )

    def advance(self, game, key, player):
        s, spec = game.state, game.spec
        s.turn = player
        name = key[0] if isinstance(key, tuple) else key
        match name:
            case "setup_support":
                game.schedule(decision("support", player=player))
            case "begin":
                s.phase = "income"
                game.schedule(
                    *(stage("income", player=int(p)) for p in s.order),
                    stage("turn", player=int(s.order[0])),
                )
            case "income":
                s.personal.eligible[:] = s.personal.flipped
                game.schedule(Frame("TRIGGER", player, ("income",)))
            case "turn":
                s.phase = "action"
                s.personal.eligible[:] = s.personal.flipped
                game.schedule(Frame("TURN", player))
            case "next":
                game.schedule(Frame("TURN", player, ("after",)))
                if s.passed[player]:
                    s.personal.pass_icons[0] = s.personal.pass_icons[1]
                    game.schedule(decision("support", player=player))
            case "end_turn":
                order = s.order.tolist()
                i = order.index(player)
                for p in order[i + 1 :] + order[: i + 1]:
                    if not s.passed[p]:
                        game.schedule(stage("turn", player=p))
                        return
                if (
                    s.round == game.rules.rounds.count
                    and "cleanup" in game.rules.rounds.skip_last
                ):
                    game.schedule(stage("finish"))
                else:
                    s.phase = "cleanup"
                    game.schedule(
                        *(stage("cleanup", player=p) for p in order), stage("reset")
                    )
            case "cleanup":
                self.cleanup_cards(game, player)
            case "reset":
                self.reset_round(game)
                if s.round == game.rules.rounds.count:
                    game.schedule(stage("finish"))
                    return
                s.round += 1
                policy = spec.policies["turn_order"]
                variant = (
                    policy.use_pass_order
                    if self.use_pass_order is None
                    else self.use_pass_order
                )
                if variant and s.round >= policy.variant_from_round:
                    s.order[:] = s.pass_order
                elif policy.next_starter == "first_pass":
                    s.order[:] = self.clockwise(game, int(s.pass_order[0]))
                s.pass_order.fill(-1)
                game.schedule(stage("begin"))
            case "finish":
                s.phase = "endgame"
                game.schedule(
                    *(stage("score", player=p) for p in range(game.players)),
                    stage("tiles"),
                )
            case "score":
                game.schedule(*self.scoring_frames(game, player))
            case "tiles":
                finish_tiles(game)
                s.phase = "terminal"
            case _:
                super(MultiProcedure, self).advance(game, key, player)

    def count(self, game, p, selector):
        if selector.metric == "edge_terrain":
            return int(
                np.count_nonzero(game.state.terrain[p, game.spec.edge_hexes] >= 0)
            )
        return super(MultiProcedure, self).count(game, p, selector)
