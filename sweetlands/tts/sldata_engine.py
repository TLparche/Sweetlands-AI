from sweetlands.engine.solo import SoloProcedure, SoloSpec
from sweetlands.engine.solo.digest import program_refs
from sweetlands.engine.solo.spec import SoloState
from sweetlands.ruleset.dsl import Model


def build_engine_data(spec):
    if not isinstance(spec, SoloSpec):
        spec = SoloSpec(spec)
    refs = program_refs(spec)

    def export(value):
        if isinstance(value, Model):
            out = {}
            for name, field in type(value).model_fields.items():
                v = getattr(value, name)
                if v is not None and name not in {"label", "review"}:
                    out[field.serialization_alias or name] = export(v)
            if id(value) in refs:
                out["_ref"] = refs[id(value)]
            return out
        if isinstance(value, (tuple, list)):
            return [export(v) for v in value]
        if isinstance(value, dict):
            return {str(k): export(v) for k, v in value.items()}
        return value

    initial = SoloState(spec, 1, 0)
    return {
        "version": 1,
        "signature": spec.signature,
        "rules": export(spec.rules),
        "defaults": {
            k: v for k, v in SoloProcedure().configuration().items() if v is not None
        },
        "options": list(SoloProcedure().configuration()),
        "index": spec.index,
        "actions": [
            [spec.layout.describe(i), *parts]
            for i, parts in enumerate(spec.layout.actions)
        ],
        "initial": {k: getattr(initial, k).ravel().tolist() for k in initial.arrays},
        "cells": list(spec.hexes),
        "edges": list(spec.edges),
        "ground": list(spec.ground),
        "capitals": sorted(spec.capitals),
        "incident": list(map(sorted, spec.incident)),
        "neighbors": list(map(sorted, spec.neighbors)),
        "edge_cells": list(map(sorted, spec.edge_cells)),
        "edge_neighbors": list(map(sorted, spec.edge_neighbors)),
        "start_edges": sorted(spec.start_edges),
        "capital_boundary": sorted(spec.capital_boundary),
        "special_terrain": sorted(spec.special_terrain),
        "zones": [[sorted(c), sorted(e)] for c, e in spec.draw_zones],
        "ports": list(map(list, spec.ports)),
        "groups": list(spec.groups),
        "faces": dict(spec.faces),
        "row_slots": [[*k, i] for k, i in spec.row_slots.items()],
        "track_limit": spec.track_limit,
        "icons": spec.card_icons,
    }
