from functools import partial

from .game import SoloGame
from .procedure import SoloProcedure
from .spec import SoloSpec


def build_factory(
    ruleset,
    character=None,
    *,
    card_effects="apply",
    card_search="choose",
    capital_edges="spokes",
):
    spec = SoloSpec(ruleset)
    return partial(
        SoloGame,
        spec,
        procedure=SoloProcedure(
            character=character,
            card_effects=card_effects,
            card_search=card_search,
            capital_edges=capital_edges,
        ),
    )


build_skip_factory = partial(build_factory, card_effects="skip")


__all__ = [
    "SoloGame",
    "SoloProcedure",
    "SoloSpec",
    "build_factory",
    "build_skip_factory",
]
