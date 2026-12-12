import pytest
from pydantic import TypeAdapter
from test_engine_cards_effects import ability, add_ore, card, deal
from test_engine_solo_rules import act, count, effect, game, keys, synthetic

from sweetlands.engine.solo import SoloProcedure, SoloSpec
from sweetlands.ruleset.dsl import Program
from sweetlands.ruleset.models import Selector


def ready_site(g, key):
    h = g.spec.hexes[key]
    g.state.terrain[0, h] = g.spec.index["terrain_types"]["plain"]
    g.state.face[h] = 0
    return h


@pytest.mark.parametrize("source", ["space", "card"])
def test_same_action_requires_funds_for_both_buildings(source):
    rules = synthetic()
    rules.maps[0].sides[0].capital_rewards = [
        TypeAdapter(Program).validate_python(add_ore(3))
    ]
    if source == "card":
        rules.cards = [
            card(
                "sample",
                abilities=[
                    ability(
                        "immediate",
                        {"op": "build", "kinds": ["post", "arch"], "max": 2},
                    )
                ],
            )
        ]
    g = game(SoloSpec(rules), SoloProcedure(pay_bonus_build=True))
    g.state.flipped[ready_site(g, "near")] = True
    g.state.occupancy.fill(-1)
    g.state.resources[0, 0] = 3
    if source == "card":
        deal(g, "sample")
        act(g, "card", "sample")
    else:
        act(g, "space", "work", "slot")
    act(g, "build", "post", "capital:0")
    assert ("build", "arch", "near") not in keys(g)
    assert g.state.buildings[0, next(iter(g.spec.capitals))] < 0
    stock = int(g.state.resources[0, 0])
    act(g, "stop")
    assert g.state.resources[0, 0] == stock + 3
    assert g.state.buildings[0, next(iter(g.spec.capitals))] >= 0


def test_placement_reward_cannot_open_second_build_site():
    rules = synthetic()
    rules.maps[0].sides[0].capital_rewards = [
        TypeAdapter(Program).validate_python({"op": "place_road", "min": 1, "max": 1})
    ]
    g = game(SoloSpec(rules))
    h = ready_site(g, "near")
    g.state.flipped[ready_site(g, "far")] = True
    g.state.occupancy.fill(-1)
    act(g, "space", "work", "slot")
    act(g, "build", "post", "capital:0")
    assert ("build", "arch", "capital:0") not in keys(g)
    assert ("build", "arch", "near") not in keys(g)
    act(g, "build", "arch", "far")
    assert g.state.points[0, 0] == 0
    assert g.state.buildings[0, g.spec.hexes["far"]] < 0
    edge = next(iter(g.spec.incident[h] & g.spec.start_edges))
    act(g, "road", g.spec.topology.edges[edge][0])
    assert g.state.flipped[h]
    assert g.state.buildings[0, g.spec.hexes["far"]] >= 0
    assert g.state.points[0, 0] > 0


def two_ability_game(separate=True):
    r = synthetic()
    effects = [
        {"op": "place_road", "min": 1, "max": 1},
        {"op": "build", "kinds": ["post"], "max": 1},
    ]
    if not separate:
        effects = [{"op": "seq", "effects": effects}]
    r.cards = [
        card(
            "sample",
            abilities=[ability("immediate", e) for e in effects],
        )
    ]
    g = game(SoloSpec(r))
    ready_site(g, "near")
    deal(g, "sample")
    act(g, "card", "sample")
    return g


def test_separate_card_abilities_can_be_resolved_in_either_order():
    g = two_ability_game()
    for order, expected in [("0", "PLACE_ROAD"), ("1", "BUILD")]:
        branch = g.clone()
        act(branch, "procedure", "ability", order)
        assert branch.state.stack[-1].kind == expected


@pytest.mark.parametrize("separate", [True, False])
def test_later_independent_build_uses_site_opened_by_earlier_card_ability(separate):
    g = two_ability_game(separate)
    if separate:
        act(g, "procedure", "ability", "0")
    h = g.spec.hexes["near"]
    edge = next(iter(g.spec.incident[h] & g.spec.start_edges))
    act(g, "road", g.spec.topology.edges[edge][0])
    assert g.state.flipped[h]
    assert (("build", "post", "near") in keys(g)) == separate


def test_industry_for_this_pass_uses_crossed_icons_and_ignores_score_balance():
    r = synthetic()
    r.selectors.append(Selector(id="current", metric="industry_points_this_pass"))
    g = game(SoloSpec(r))
    g.state.points[0, :] = 50
    g.state.buildings[0, next(iter(g.spec.capitals))] = g.spec.index["buildings"][
        "post"
    ]
    assert count(g, "current") == 0
    effect(g, op="track", track="line", steps=1)
    act(g, "track", "line")
    assert count(g, "current") == 2
    g.state.pass_icons[0] = 2
    assert count(g, "current") == 2


def test_rabbit_does_not_repeat_the_build_site_reward():
    r = synthetic()
    r.maps[0].sides[0].capital_rewards = [
        TypeAdapter(Program).validate_python(add_ore(4))
    ]
    g = game(SoloSpec(r))
    g.state.tracks[0, g.spec.index["tracks"]["field"]] = 1
    effect(g, op="build", kinds=["post"], max=1)
    act(g, "build", "post", "capital:0")
    stock = int(g.state.resources[0, 0])
    effect(g, op="rabbit", n=1)
    act(g, "target", "capital:0")
    assert g.state.resources[0, 0] == stock


def test_ports_need_a_terrain_path_but_no_roads():
    g = game(SoloSpec(synthetic()))
    ready_site(g, "far")
    assert count(g, "ports") == 0
    ready_site(g, "near")
    assert not g.state.roads.any() and not g.state.flipped.any()
    assert count(g, "ports") == 1
