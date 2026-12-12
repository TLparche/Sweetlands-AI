import pytest
from pydantic import TypeAdapter
from test_engine_cards_effects import deal, force, search_game
from test_engine_solo_rules import act, effect, game, keys, synthetic

from sweetlands.engine.solo import SoloSpec
from sweetlands.ruleset.dsl import Condition, Program
from sweetlands.ruleset.models import Item


@pytest.mark.parametrize(
    "holding,position,allowed", [(0, 0, False), (0, 1, True), (2, 0, True)]
)
def test_either_row_requirement_unlocks_building(holding, position, allowed):
    rules = synthetic()
    row = next(row for row in rules.personal_boards[0].rows if row.building == "arch")
    row.requires = TypeAdapter(Condition).validate_python(
        {
            "test": "any",
            "conditions": [
                {"test": "holding", "resource": "ore", "at_least": 2},
                {"test": "level", "track": "line", "at_least": 1},
            ],
        }
    )
    g = game(SoloSpec(rules))
    g.state.resources[0, 0] = holding
    g.state.tracks[0, g.spec.index["tracks"]["line"]] = position
    effect(g, op="build", kinds=["arch"], max=1)
    assert (("build", "arch", "capital:0") in keys(g)) is allowed


def test_track_discount_applies_to_build_within_same_action():
    rules = synthetic()
    rules.resources.append(Item(id="metal"))
    rules.rounds.solo.iron = "metal"
    adapter = TypeAdapter(Program)
    level = next(level for level in rules.tracks[0].levels if level.position == 1)
    level.rewards = [
        adapter.validate_python(
            {"op": "modifier", "target": "build.wood_cost", "delta": -1}
        )
    ]
    space = rules.spaces[0]
    space.rewards.insert(
        0, adapter.validate_python({"op": "track", "track": "line", "steps": 1})
    )
    g = game(SoloSpec(rules))
    g.state.occupancy.fill(-1)
    act(g, "space", "work", "slot")
    act(g, "track", "line")
    ore = g.spec.index["resources"]["ore"]
    balance = int(g.state.resources[0, ore])
    act(g, "build", "post", "capital:0")
    assert g.state.resources[0, ore] == balance - 1


@pytest.mark.parametrize("track", ["field", "line", "ridge"])
def test_single_step_bonus_can_be_declined(track):
    g = game(SoloSpec(synthetic()))
    effect(g, op="track", track=track, steps=1, up_to=True)
    assert keys(g) == {("stop",), ("track", track)}
    act(g, "stop")
    assert g.position(track) == 0


def test_short_search_keeps_cost_and_excludes_discards():
    g = search_game("choose")
    deal(g, "b")
    effect(g, op="discard", n=1)
    act(g, "discard", "b")
    old = g.state.resources[0, 0]
    effect(
        g,
        op="optional_repeat",
        max=1,
        cost=[{"op": "pay", "res": {"ore": 2}}],
        effect={"op": "search_cards", "icon": "spot", "color": "violet", "n": 3},
    )
    act(g, "procedure", "accept")
    assert keys(g) == {("procedure", "search", "a")}
    act(g, "procedure", "search", "a")
    assert g.state.stack[-1].params == ("shuffle",)
    g.sample_chance()
    assert g.state.resources[0, 0] == old - 2 and g.state.hand.sum() == 1
    assert g.state.discard_pile[g.spec.index["cards"]["b"]] == 1


def test_empty_draw_pile_recycles_only_discarded_cards():
    g = search_game("choose")
    for key in "abcd":
        deal(g, key)
    effect(g, op="discard", n=2)
    act(g, "discard", "b")
    act(g, "discard", "d")
    effect(g, op="draw", n=2)
    assert keys(g) == {("chance_card", "b"), ("chance_card", "d")}
    assert set(dict(g.chance_outcomes()).values()) == {0.5}
    force(g, "d")
    force(g, "b")
    assert g.state.hand.sum() == 4 and g.state.discard_pile.sum() == 0
