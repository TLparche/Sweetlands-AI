import json
from dataclasses import asdict, dataclass
from operator import index
from pathlib import Path

from .common import engine_config, save_json


@dataclass
class Replay:
    ruleset_hash: str
    config: dict
    seed: int
    actions: list[int]

    @classmethod
    def capture(cls, game, seed, actions, *, character=None):
        return cls(
            game.spec.ruleset_hash,
            {"character": character, **engine_config(game)},
            index(seed),
            [index(action) for action in actions],
        )

    @classmethod
    def from_dict(cls, document):
        return cls(
            **{
                key: document[key]
                for key in ("ruleset_hash", "config", "seed", "actions")
            }
        )

    @classmethod
    def load(cls, path):
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def save(self, path):
        save_json(path, asdict(self))

    def initial_game(self, make_game):
        game = make_game(self.seed)
        if self.ruleset_hash != game.spec.ruleset_hash:
            raise ValueError("replay ruleset hash mismatch")
        actual = {"character": self.config["character"], **engine_config(game)}
        if actual != self.config:
            raise ValueError("replay engine configuration mismatch")
        return game

    def play(self, make_game):
        game = self.initial_game(make_game)
        for action in self.actions:
            game.apply(action)
        return game
