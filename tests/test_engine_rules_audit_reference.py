import json

import pytest

from sweetlands.engine.solo import SoloGame, SoloSpec
from sweetlands.engine.solo.procedure import stage
from sweetlands.paths import PrivateDataMissing, private_dir
from sweetlands.ruleset import load_ruleset
from sweetlands.ruleset.dsl import Count
from sweetlands.ruleset.models import Selector
from sweetlands.ruleset.stage import effective_dir

pytestmark = pytest.mark.private


@pytest.fixture(scope="module")
def reference():
    try:
        root = private_dir()
    except PrivateDataMissing:
        pytest.skip("reference data unavailable")
    path = root / "work/r2m/benchmarks.json"
    if not path.is_file():
        pytest.skip("reference data unavailable")
    return json.loads(path.read_bytes()), SoloSpec(load_ruleset(effective_dir(root)))


class FormulaGame(SoloGame):
    def quantity(self, player, expr):
        if isinstance(expr, Count) and expr.count in self.counts:
            return self.counts[expr.count]
        return super().quantity(player, expr)


def test_reference_score_items_and_every_band_boundary(reference):
    doc, spec = reference
    g = SoloGame(spec, 0)
    for key, bands in doc["printed"]["bands"].items():
        i = spec.index["tracks"][key]
        counter = Selector(id="band", metric="score_band", track=key)
        for pos in range(spec.track_limit[i] + 1):
            g.state.tracks[0, i] = pos
            assert g.procedure.count(g, 0, counter) == sum(pos >= n for n in bands)
    cases = [r for r in doc["games"] if "formula_example" in r]
    assert cases
    for row in cases:
        example = row["formula_example"]
        g = FormulaGame(spec, 0)
        g.counts = example["counts"]
        for key, pos in example["positions"].items():
            g.state.tracks[0, spec.index["tracks"][key]] = pos
        g.state.stack.clear()
        g.schedule(stage("finish"))
        g._pump()
        scores = g.score_breakdown()
        assert scores == {key: row["final"][key] for key in scores}
        assert g.scores()[0] == row["final"]["score"]


def test_printed_discount_levels_and_character_free_windows(reference):
    doc, spec = reference
    printed = doc["printed"]
    g = SoloGame(spec, 0, character=printed["character"])
    track = spec.index["tracks"][printed["track"]]
    discounts = {
        str(n): reward.delta
        for n, level in spec.levels[track].items()
        for reward in level.rewards
        if reward.op == "modifier" and reward.target == "build.wood_cost"
    }
    assert discounts == printed["food_discounts"]
    for key, threshold in printed["free"].items():
        rule = g.rules.conversions[spec.index["conversions"][key]]
        flag = rule.cost[0].target
        g.state.modifiers[0][flag] = 1
        for pos in (threshold - 1, threshold, threshold + 1):
            g.state.tracks[0, track] = pos
            assert g.condition(0, rule.cond) == (pos >= threshold)
        g.effects(0, rule.cost)
        g._pump()
        assert not g.condition(0, rule.cond)


def test_solo_setup_excludes_extra_boards(reference):
    _, spec = reference
    root = private_dir()
    full = load_ruleset(effective_dir(root))
    excluded = {key for board in full.imitation_boards for key in board.spaces}
    assert excluded and excluded.isdisjoint(spec.index["spaces"])


def test_final_track_requires_payment_and_draws_before_free_install(reference):
    doc, spec = reference
    g = SoloGame(spec, 0)
    for key in doc["printed"]["bands"]:
        i = spec.index["tracks"][key]
        last = spec.track_limit[i]
        g.state.tracks[0, i] = last - 1
        g.state.diamonds[0] = 0
        assert not list(g.marker_options(key))
        g.state.diamonds[0] = 1
        assert list(g.marker_options(key)) == [0]
    g.state.stack.clear()
    i = spec.index["tracks"][doc["printed"]["install_track"]]
    g._move_marker(doc["printed"]["install_track"], 0)
    g._pump()
    assert g.state.diamonds[0] == 0 and g.state.stack[-1].kind == "CARD_CHANCE"
    before = int(g.state.hand.sum())
    g.sample_chance()
    assert g.state.hand.sum() == before + 1


def test_regular_faces_offer_single_choice_and_support_replaces_previous_set(reference):
    doc, spec = reference
    g = SoloGame(spec, 0)
    for terrain in doc["printed"]["choice_terrain"]:
        for i in spec.faces[terrain]:
            (reward,) = spec.settings.faces[i].rewards
            assert reward.op == "choice" and reward.pick == 1
            assert {o.op for o in reward.options} == {"gain_income", "allocate_steps"}
    for index in range(len(spec.settings.support)):
        g.assign_support(0, index)
        start = sum(map(len, spec.settings.support[:index]))
        assigned = g.state.support_board[
            start : start + len(spec.settings.support[index])
        ]
        assert set(g.state.support_tiles[0].nonzero()[0]) == set(assigned)
