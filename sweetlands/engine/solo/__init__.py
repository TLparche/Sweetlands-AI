from functools import partial

from .game import SoloGame
from .procedure import SoloProcedure
from .spec import SoloSpec


def build_factory(ruleset, character=None):
    spec = SoloSpec(ruleset)
    return partial(SoloGame, spec, procedure=SoloProcedure(character=character))


__all__ = ["SoloGame", "SoloProcedure", "SoloSpec", "build_factory"]
