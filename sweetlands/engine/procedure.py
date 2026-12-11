from dataclasses import asdict, dataclass

import numpy as np

from .state import Frame, State


@dataclass(frozen=True, slots=True)
class Procedure:
    free_limit: int = 1

    def __post_init__(self):
        if self.free_limit < 0:
            raise ValueError("negative free action limit")

    def configuration(self):
        return asdict(self)

    def make_state(self, spec, players, seed):
        return State(spec, players, seed)

    def options(self, game, frame):
        raise NotImplementedError("procedure decision requires options")

    def choose(self, game, frame, option):
        raise NotImplementedError("procedure decision requires a handler")

    def start(self, game):
        s, spec = game.state, game.spec
        for p in range(game.players):
            if game.rules.characters:
                i = p % len(game.rules.characters)
                character = game.rules.characters[i]
                s.characters[p] = i
                s.boards[p] = spec.index["personal_boards"][character.board]
                for name, amounts in (
                    ("resources", character.starting_resources),
                    ("income", character.starting_income),
                ):
                    for key, amount in amounts.items():
                        getattr(s, name)[p, spec.index["resources"][key]] = amount
                s.diamonds[p] = character.starting_diamonds
        game.schedule(
            *(Frame("TRIGGER", p, ("immediate",)) for p in range(game.players)),
            Frame("PROCEDURE", 0, ("begin",)),
        )

    def advance(self, game, stage, player):
        s, schedule = game.state, game.rules.rounds
        match stage:
            case "begin":
                s.phase = "action"
                s.turn = 0
                n = schedule.draw[s.round - 1]
                game.schedule(
                    *(Frame("DRAW", p, remaining=n) for p in range(game.players)),
                    Frame("TURN", s.turn),
                )
            case "next":
                for offset in range(1, game.players + 1):
                    p = (player + offset) % game.players
                    if not s.passed[p]:
                        s.turn = p
                        game.schedule(Frame("TURN", p))
                        return
                game.schedule(Frame("PROCEDURE", 0, ("income",)))
            case "income":
                s.phase = "income"
                s.resources += s.income
                game.schedule(
                    *(Frame("TRIGGER", p, ("income",)) for p in range(game.players)),
                    Frame("PROCEDURE", 0, ("cleanup",)),
                )
            case "cleanup":
                s.phase = "cleanup"
                discards = (
                    Frame("DISCARD", p, remaining=n, minimum=n)
                    for p in range(game.players)
                    if (n := int(s.hand[p].sum()) - schedule.cleanup_keep) > 0
                )
                game.schedule(*discards, Frame("PROCEDURE", 0, ("end_round",)))
            case "end_round":
                s.occupancy.fill(-1)
                if s.round == schedule.count:
                    s.phase = "endgame"
                    game.schedule(
                        *(
                            Frame("TRIGGER", p, ("endgame",))
                            for p in range(game.players)
                        ),
                        Frame("PROCEDURE", 0, ("finish",)),
                    )
                else:
                    s.round += 1
                    s.passed.fill(False)
                    game.schedule(Frame("PROCEDURE", 0, ("begin",)))
            case "finish":
                s.phase = "terminal"
            case _:
                raise ValueError(f"unknown procedure stage {stage}")

    def scores(self, game):
        return game.state.points.sum(axis=1)

    def count(self, game, player, selector):
        s, idx = game.state, game.spec.index
        if selector.metric == "collection_size" and selector.resource is not None:
            return int(s.resources[player, idx["resources"][selector.resource]])
        raise NotImplementedError(f"unknown selector metric {selector.metric}")

    def placement_allowed(self, game, player, kind, site, item):
        s = game.state
        match kind:
            case "terrain":
                return s.terrain[player, site] < 0
            case "road":
                return not s.roads[player, site]
            case "build":
                return s.buildings[player, site] < 0
            case "target":
                return not s.rabbits[player, site]
            case _:
                raise ValueError(f"unknown placement {kind}")

    def owned(self, game, player, section):
        s, r = game.state, game.rules
        if section == "characters" or section == "personal_boards":
            field = s.characters if section == "characters" else s.boards
            i = field[player]
            if i >= 0:
                yield getattr(r, section)[i]
        elif section == "buildings":
            for i in s.buildings[player]:
                if i >= 0:
                    yield r.buildings[i]
        else:
            counts = s.tableau if section == "cards" else getattr(s, section)
            for i in np.flatnonzero(counts[player]):
                item = getattr(r, section)[i]
                if item.enabled:
                    for _ in range(int(counts[player, i])):
                        yield item

    def special(self, game, player, effect):
        game.unresolved(player, effect.op, getattr(effect, "note_ref", effect.op))
