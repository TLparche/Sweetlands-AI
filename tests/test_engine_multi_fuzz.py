import os
import random

import numpy as np
import pytest
from test_engine_multi_rules import rules

from sweetlands.engine import CHANCE
from sweetlands.engine.multi import MultiGame, MultiSpec


@pytest.mark.parametrize("players", (2, 3, 4))
def test_random_tables(players):
    spec = MultiSpec(rules(), players)
    ore = spec.index["resources"]["ore"]
    for seed in range(int(os.environ.get("SL_MULTI_FUZZ_GAMES", "20"))):
        rng = random.Random(seed)
        game = MultiGame(spec, seed, allow_duplicate_characters=players == 4)
        s = game.state
        resources = s.resources.copy()
        cards = s.draw_pile.copy()
        occupied = s.occupancy.copy()
        claims = s.owners.copy()
        for _ in range(400):
            if game.is_terminal():
                break
            actor, turn, round_no = game.current_actor, s.turn, s.round
            if actor == CHANCE:
                action = game.sample_chance()
            else:
                action = rng.choice(game.legal_actions())
                game.apply(action)
            key = game.layout.decode(action)
            if key[0] == "space":
                resources[turn, ore] -= 5 if key[1] == "store" else 2
                slot = spec.slot_index[key[1:]]
                assert occupied[slot] == -1
                occupied[slot] = turn
            if key[:2] == ("procedure", "copy"):
                resources[turn, ore] -= 5
            if round_no < s.round:
                occupied.fill(-1)
            assert (resources == s.resources).all() and (resources >= 0).all()
            assert (s.occupancy == occupied).all()
            assert (
                cards
                == s.hand.sum(axis=0)
                + s.tableau.sum(axis=0)
                + s.draw_pile
                + s.discard_pile
            ).all()
            assert (s.hand >= 0).all() and (s.draw_pile >= 0).all()
            assert (s.diamonds >= 0).all() and (s.discs >= 0).all()
            assert np.array_equal(s.owners[claims >= 0], claims[claims >= 0])
            claims[:] = s.owners
            assert (
                np.count_nonzero(claims >= 0) <= 3
                and not (s.open_milestones & (claims >= 0)).any()
            )
            if key[:2] == ("procedure", "support"):
                occupied_support = [int(pos) for pos in s.tokens if pos >= 0]
                assert len(occupied_support) == len(set(occupied_support))
                for p, pos in enumerate(s.tokens):
                    if pos >= 0:
                        tile = s.support_board[pos]
                        assert s.support_tiles[p, tile] == s.support_tiles[p].sum() == 1
            assert np.count_nonzero(s.passed) == np.count_nonzero(s.pass_order >= 0)
        assert (
            game.is_terminal() and game.winners() and s.round == spec.rules.rounds.count
        )
