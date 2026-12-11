import random
from pathlib import Path

import numpy as np
import pytest

from sweetlands.engine import (
    CHANCE,
    TERMINAL,
    Frame,
    Game,
    GameSpec,
    Procedure,
    State,
    Topology,
)
from sweetlands.ruleset import load_ruleset

TOY = Path(__file__).parent / "fixtures" / "ruleset_toy"


@pytest.fixture(scope="module")
def spec():
    return GameSpec(load_ruleset(TOY))


def test_seeded_replay_golden(spec):
    assert (
        spec.ruleset_hash
        == "cd6d6ca3b82007ae0b8eb6ba77a9224b4b0417774be9db33feec3cd71aaabc37"
    )
    trace = [36, 35, 34, 0, 27, 29, 24, 17, 4, 11, 9, 6, 27, 35, 6]
    for sample in (False, True):
        game = Game(spec, 23)
        for action in trace:
            if sample and game.current_actor == CHANCE:
                assert game.sample_chance() == action
            else:
                game.apply(action)
        assert game.current_actor == TERMINAL
        assert game.scores().tolist() == [0]
        assert (
            game.state_hash()
            == "7a53186e464e484d191479511820bc9a56c28e5153d8bed691feba0cb4d530b7"
        )


def test_layout_stability_observations_and_clone_isolation(spec):
    rules = load_ruleset(TOY)
    rules.spaces.reverse()
    rules.resources.reverse()
    rules.cards.reverse()
    alternate = GameSpec(rules)
    assert alternate.layout.actions == spec.layout.actions
    game = Game(spec, 9, players=2)
    assert game.state_hash() == Game(alternate, 9, players=2).state_hash()
    assert len(game.layout) == sum(map(len, game.layout.segments.values()))
    for i in range(len(game.layout)):
        assert game.layout.parse(game.layout.describe(i)) == i
    observations = game.observe(1)
    assert all(isinstance(v, np.ndarray) for v in observations.values())
    assert observations["ground"].tolist() == [0, 0]
    observations["resources"].fill(5)
    assert game.state.resources[1, 0] == 4
    copy = game.clone()
    for field in game.state.arrays:
        assert not np.shares_memory(
            getattr(game.state, field), getattr(copy.state, field)
        )
    current = game.state_hash()
    copy.sample_chance()
    copy.state.modifiers[0]["m"] = 1
    assert copy.state_hash() != current == game.state_hash()
    with pytest.raises(ValueError):
        game.apply(-1)
    with pytest.raises(ValueError):
        Game(spec, 9, players=3)


def test_synthetic_axial_topology():
    top = Topology.from_axial(
        (f"u{i}", x, y) for i, (x, y) in enumerate(((0, 0), (1, 0), (0, 1)))
    )
    assert len(top.cells) == 3
    assert sum(len(cells) == 2 for _, cells in top.edges) == 3
    assert len(top.edges) == 15
    assert len({v for _, ends in top.endpoints for v in ends}) == 13
    with pytest.raises(ValueError):
        Topology.from_axial([("u", 0, 0), ("v", 0, 0)])


def test_custom_procedure_decision_roundtrips_in_search_state():
    class ExtraState(State):
        __slots__ = ("markers",)
        arrays = (*State.arrays, "markers")

    class ExtraProcedure(Procedure):
        def make_state(self, spec, players, seed):
            s = ExtraState(spec, players, seed)
            s.markers = np.zeros(players, dtype=np.int64)
            return s

        def start(self, game):
            game.schedule(Frame("PROCEDURE_CHOICE", 0, ("select",)))

        def options(self, game, frame):
            assert frame.params == ("select",)
            return [("left",), ("right",)]

        def choose(self, game, frame, option):
            game.state.markers[frame.player] = 1 if option == ("left",) else 2

    spec = GameSpec(load_ruleset(TOY), procedure_actions=[("left",), ("right",)])
    game = Game(spec, 22, procedure=ExtraProcedure())
    branch = game.clone()
    assert game.legal_actions() == list(spec.layout.segments["procedure"])
    game.apply(spec.layout.encode("procedure", "left"))
    branch.apply(spec.layout.encode("procedure", "right"))
    assert game.is_terminal() and branch.is_terminal()
    assert game.state.markers.tolist() == [1] and branch.state.markers.tolist() == [2]
    assert game.state_hash() != branch.state_hash()


def test_random_playouts_and_replay(spec):
    driver = random.Random(761)
    for seed in range(1000):
        players = 1 + seed % 2
        game = Game(spec, seed, players)
        replay = Game(spec, seed, players)
        copy = None
        for step in range(128):
            assert np.all(game.state.resources >= 0)
            assert np.all(game.state.hand >= 0)
            assert np.all(game.state.tracks <= spec.track_limit)
            cards = (
                game.state.hand.sum(axis=0)
                + game.state.tableau.sum(axis=0)
                + game.state.draw_pile
                + game.state.discard_pile
            )
            for frame in game.state.stack:
                if frame.kind == "PLAY":
                    cards[frame.params[0]] += 1
            assert np.array_equal(cards, [1, 1])
            if game.is_terminal():
                break
            mask = game.legal_mask()
            assert mask.dtype == np.bool_ and mask.shape == (len(spec.layout),)
            actions = np.flatnonzero(mask).tolist()
            assert actions
            for action in actions:
                trial = game.clone()
                trial.apply(action)
            if step == 2:
                copy = game.clone()
            if game.current_actor == CHANCE:
                assert abs(sum(w for _, w in game.chance_outcomes()) - 1) < 1e-12
                action = game.sample_chance()
                if copy:
                    assert action == copy.sample_chance()
            else:
                action = driver.choice(actions)
                game.apply(action)
                if copy:
                    copy.apply(action)
            replay.apply(action)
            if seed < 8:
                assert game.state_hash() == replay.state_hash()
        else:
            pytest.fail(f"seed {seed} exceeded the decision bound")
        assert not game.legal_mask().any()
        assert (
            game.current_actor == TERMINAL
            and game.state.round == spec.rules.rounds.count
        )
        assert game.state_hash() == copy.state_hash() == replay.state_hash()
