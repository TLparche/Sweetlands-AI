import json
import random
from pathlib import Path

import numpy as np
import pytest

from sweetlands.engine import CHANCE
from sweetlands.engine.solo import SoloGame, SoloProcedure, SoloSpec
from sweetlands.engine.state import Frame
from sweetlands.env import SoloEnv
from sweetlands.paths import PrivateDataMissing, private_dir
from sweetlands.ruleset import load_ruleset
from sweetlands.ruleset.stage import effective_dir
from sweetlands.ruleset.validation import validate

pytestmark = pytest.mark.private


@pytest.fixture(scope="module")
def card_stage():
    try:
        root = private_dir()
    except PrivateDataMissing:
        pytest.skip("private card scenarios unavailable")
    stage = Path(effective_dir(root))
    cases = stage.parent / "scenarios" / "cards.json"
    if not cases.is_file():
        cases = root / "scenarios" / "cards.json"
    if not cases.is_file():
        pytest.skip("private card scenarios unavailable")
    report = validate(stage, allow_draft=True)
    assert report["valid"] and not report["warnings"] and report["manual"]["count"] == 0
    return SoloSpec(load_ruleset(stage)), json.loads(cases.read_text(encoding="utf-8"))


def test_printed_card_examples(card_stage):
    spec, cases = card_stage
    for case in cases:
        g = SoloGame(spec, 0, character=case["character"])
        s = g.state
        s.stack.clear()
        s.phase = "action"
        s.diamonds.fill(0)
        for key in ("resources", "income", "points"):
            values = getattr(s, key)
            values.fill(0)
            index = spec.index["score_kinds" if key == "points" else "resources"]
            for item, n in case.get(key, {}).items():
                values[0, index[item]] = n
        for key in ("hand", "tableau"):
            for card in case.get(key, []):
                i = spec.index["cards"][card]
                s.draw_pile[i] -= 1
                getattr(s, key)[0, i] += 1
        if case["action"] == "play":
            g.schedule(Frame("TURN", 0))
            g.apply(g.layout.encode("card", case["card"]))
            for choice in case.get("order", []):
                g.apply(g.layout.encode("procedure", "ability", str(choice)))
            if case.get("exchange"):
                g.apply(g.layout.encode("procedure", "accept"))
        else:
            assert case["action"] == "pass_cards"
            g.schedule(Frame("TRIGGER", 0, ("pass", "cards")))
            g._pump()
        for key, expected in case["after"].items():
            index = spec.index["score_kinds" if key == "points" else "resources"]
            for item, n in expected.items():
                assert getattr(s, key)[0, index[item]] == n, case


@pytest.mark.parametrize("seed,mode", [(15, "choose"), (28, "reveal")])
def test_card_policy_rollouts(card_stage, seed, mode):
    spec, _ = card_stage
    for character in spec.rules.characters:
        g = SoloGame(
            spec,
            seed,
            procedure=SoloProcedure(character=character.id, card_search=mode),
        )
        rng = random.Random(seed)
        dealt = False
        total = int(g.state.draw_pile.sum())
        for step in range(2000):
            if g.is_terminal():
                break
            fork = g.clone() if step % 29 == 0 else None
            options = g.legal_actions()
            assert options
            if g.current_actor == CHANCE:
                action = g.sample_chance()
                assert action in options
            else:
                action = rng.choice(options)
                g.apply(action)
            if fork:
                fork.apply(action)
                assert fork.state_hash() == g.state_hash()
            s = g.state
            assert (
                min(s.hand.min(), s.income.min(), s.resources.min(), s.diamonds.min())
                >= 0
            )
            assert (
                s.hand.sum()
                + s.tableau.sum()
                + s.draw_pile.sum()
                + s.discard_pile.sum()
                == total
            )
            floor = spec.rules.rounds.hand_floor[s.round - 1]
            dealt |= s.hand.sum() >= floor
            if dealt:
                assert s.hand.sum() >= floor
            assert np.all(s.tableau[0, s.installed >= 0] > 0)
        assert g.is_terminal() and g.state.round == spec.rules.rounds.count
        assert not any(
            event == "manual" or event.startswith("skip.")
            for _, event, _ in g.state.log
        )
        assert sum(g.score_breakdown().values()) == int(g.scores()[0])


@pytest.mark.parametrize("expose", [True, False])
def test_solo_environment_with_card_effects(card_stage, expose):
    spec, _ = card_stage
    env = SoloEnv(lambda seed: SoloGame(spec, seed), expose_chance=expose)
    rng = random.Random(6)
    observation, info = env.reset(seed=6)
    for _ in range(2000):
        assert env.observation_space.contains(observation)
        actions = np.flatnonzero(info["action_mask"])
        assert len(actions)
        observation, _, done, truncated, info = env.step(int(rng.choice(actions)))
        assert not truncated
        if done:
            break
    assert done and env.observation_space.contains(observation)
