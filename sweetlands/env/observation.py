import numpy as np
from gymnasium import spaces


class ObservationEncoder:
    cell_fields = ("ground", "terrain", "buildings", "rabbits")
    edge_fields = ("roads",)

    def __init__(self, spec, observation, *, phases=(), flat=False):
        self.flat = flat
        self.phases = tuple(
            dict.fromkeys(
                (
                    "setup",
                    "action",
                    "income",
                    "cleanup",
                    "endgame",
                    "terminal",
                    *spec.rules.rounds.phases,
                    *phases,
                )
            )
        )
        excluded = {*self.cell_fields, *self.edge_fields, "phase", "action_mask"}
        self.vector_fields = tuple(sorted(observation.keys() - excluded))
        width = sum(observation[key].size for key in self.vector_fields) + len(
            self.phases
        )
        self.shapes = {
            "vector": (width,),
            "cells": (len(spec.hexes), len(self.cell_fields)),
            "edges": (len(spec.edges), len(self.edge_fields)),
        }
        if flat:
            size = sum(int(np.prod(shape)) for shape in self.shapes.values())
            self.space = spaces.Box(-np.inf, np.inf, (size,), np.float32)
        else:
            self.space = spaces.Dict(
                {
                    name: spaces.Box(-np.inf, np.inf, shape, np.float32)
                    for name, shape in self.shapes.items()
                }
            )

    def encode(self, observation):
        phase = np.zeros(len(self.phases), dtype=np.float32)
        phase[self.phases.index(str(observation["phase"].item()))] = 1
        tensors = {
            "vector": np.concatenate(
                [*(observation[key].ravel() for key in self.vector_fields), phase],
                dtype=np.float32,
            ),
            "cells": np.stack(
                [observation[k] for k in self.cell_fields], axis=1, dtype=np.float32
            ),
            "edges": observation["roads"].astype(np.float32).reshape(-1, 1),
        }
        if self.flat:
            return np.concatenate([array.ravel() for array in tensors.values()])
        return tensors
