from functools import lru_cache

import numpy as np

from sweetlands.ruleset.dsl import EffectNode, Model
from sweetlands.ruleset.models import Ability, Rule


@lru_cache(maxsize=8)
def program_refs(spec):
    refs = {}

    def visit(value):
        if isinstance(value, Model):
            if isinstance(value, (EffectNode, Ability, Rule)):
                refs[id(value)] = len(refs) + 1
            for name in type(value).model_fields:
                visit(getattr(value, name))
        elif isinstance(value, (list, tuple)):
            for element in value:
                visit(element)
        elif isinstance(value, dict):
            for key in sorted(value):
                visit(value[key])

    visit(spec.rules)
    return refs


def digest(game):
    s = game.state
    refs = program_refs(game.spec)

    def param(value):
        if isinstance(value, Model):
            if id(value) in refs:
                return {"ref": refs[id(value)]}
            return value.model_dump(mode="json", by_alias=True, exclude_none=True)
        if isinstance(value, (list, tuple)):
            return [param(v) for v in value]
        return value.item() if isinstance(value, np.generic) else value

    return {
        **{key: getattr(s, key).ravel().tolist() for key in s.arrays},
        "round": s.round,
        "phase": s.phase,
        "turn": s.turn,
        "log": param(s.log),
        "modifiers": dict(s.modifiers[0]),
        "stack": [
            {
                "kind": f.kind,
                "params": param(f.params),
                "remaining": f.remaining,
                "minimum": f.minimum,
                "free_used": f.free_used,
            }
            for f in s.stack
        ],
    }


def chance_keys(game):
    return [(game.layout.describe(i), weight) for i, weight in game.chance_outcomes()]
