import pytest
from test_engine_cards_effects import ability, add_ore, card, deal
from test_engine_solo_rules import act, count, effect, game, keys, synthetic

from sweetlands.engine.solo import SoloProcedure, SoloSpec, build_factory
from sweetlands.ruleset.models import Ability, Rule, Selector, TerrainType, TileFace


def conversion_rules():
    rules = synthetic()
    rules.conversions = [
        Rule.model_validate(
            {"id": "trade", "trigger": "immediate", "cost": [], "effect": add_ore(1)}
        )
    ]
    return rules


@pytest.mark.parametrize(
    "placement",
    [
        {"op": "build", "max": 1, "kinds": ["post"]},
        {"op": "place_terrain", "min": 0, "max": 1, "types": ["plain"]},
        {"op": "place_road", "min": 0, "max": 1},
    ],
)
def test_free_action_window(placement):
    g = game(SoloSpec(conversion_rules()))
    action = ("convert", "trade")
    assert action in keys(g)
    act(g, *action)
    effect(g, **placement)
    assert action not in keys(g)
    with pytest.raises(ValueError, match="illegal action"):
        act(g, *action)
    act(g, "stop")
    assert action in keys(g)


def test_income_placement_cannot_use_a_conversion():
    rules = conversion_rules()
    rules.income.append(
        Rule.model_validate(
            {
                "id": "zz",
                "trigger": "income",
                "effect": {"op": "place_road", "min": 0, "max": 1},
            }
        )
    )
    g = game(SoloSpec(rules))
    assert g.state.phase == "income" and g.state.stack[-1].kind == "PLACE_ROAD"
    assert ("convert", "trade") not in keys(g)
    act(g, "stop")
    assert g.state.phase == "action" and ("convert", "trade") in keys(g)


def special_rules():
    rules = synthetic()
    rules.maps[0].sides[0].draw_zones = []
    rules.terrain_types.append(TerrainType(id="odd", special=True))
    rules.rounds.solo.faces.append(
        TileFace.model_validate(
            {"terrain": "odd", "supply": 1, "rewards": [add_ore(3)]}
        )
    )
    for tile in rules.maps[0].sides[0].hexes:
        if tile.id in ("near", "far"):
            tile.terrain = "odd"
    return rules


def test_special_face_supply_flip_and_build_rewards():
    g = game(SoloSpec(special_rules()))
    before = g.state.resources.copy()
    for key in ("near", "far"):
        effect(g, op="place_terrain", types=["odd"], min=1, max=1)
        act(g, "terrain", key, "odd")
    assert (g.state.resources == before).all()
    near = g.spec.hexes["near"]
    effect(g, op="place_road", min=1, max=1)
    edge = next(
        k
        for k in keys(g)
        if k[0] == "road" and g.spec.edges[k[1]] in g.spec.incident[near]
    )
    act(g, *edge)
    assert g.state.flipped[near] and g.state.resources[0, 0] == before[0, 0] + 3
    g.state.occupancy.fill(-1)
    act(g, "space", "work", "slot")
    fee = g._costs(g._row("post"), g.available_slots(g._row("post"))[0], "work")[0].res[
        "ore"
    ]
    balance = int(g.state.resources[0, 0])
    act(g, "build", "post", "near")
    assert g.state.resources[0, 0] == balance - fee
    act(g, "stop")
    assert g.state.resources[0, 0] == balance - fee + 3


def test_terrain_type_counts_exclude_specials_but_totals_include_them():
    rules = special_rules()
    g = game(SoloSpec(rules))
    s, spec = g.state, g.spec
    for key, kind in [("near", "odd"), ("far", "odd"), ("upper", "plain")]:
        h = spec.hexes[key]
        s.terrain[0, h] = spec.index["terrain_types"][kind]
        s.flipped[h] = True
        s.buildings[0, h] = spec.index["buildings"]["post"]

    def measure(metric, **fields):
        return g.procedure.count(g, 0, Selector(id="counter", metric=metric, **fields))

    assert measure("largest_terrain_count") == 1
    for metric in ("placed_terrain", "flipped_terrain", "placed_buildings"):
        assert measure(metric) == 3
        assert measure(metric, terrain="plain") == 1
        assert measure(metric, terrain="odd") == 0
    s.terrain[0, spec.hexes["upper"]] = -1
    assert measure("largest_terrain_count") == 0


def test_capital_edge_modes_and_extension():
    rules = synthetic()
    default = build_factory(rules)(3)
    spokes = build_factory(rules, capital_edges="spokes")(3)
    all_edges = build_factory(rules, capital_edges="all")(3)
    assert default.state_hash() == spokes.state_hash() != all_edges.state_hash()
    with pytest.raises(ValueError, match="capital edge"):
        SoloProcedure(capital_edges="typo")
    spec = spokes.spec
    capital = next(iter(spec.capitals))
    boundary = {edge for edge, cells in enumerate(spec.edge_cells) if capital in cells}
    boundary_vertices = {v for e in boundary for v in spec.topology.endpoints[e][1]}
    outward = {
        e
        for e, (_, ends) in enumerate(spec.topology.endpoints)
        if e not in boundary and boundary_vertices.intersection(ends)
    }
    assert outward and boundary

    def roads(g):
        effect(g, op="place_road", min=0, max=2)
        return {spec.edges[k[1]] for k in keys(g) if k[0] == "road"}

    assert roads(all_edges) == boundary | outward
    assert roads(spokes) == outward
    edge = next(iter(outward))
    act(spokes, "road", spec.topology.edges[edge][0])
    extensions = {spec.edges[k[1]] for k in keys(spokes) if k[0] == "road"}
    assert not extensions & boundary
    assert extensions == (outward | spec.edge_neighbors[edge]) - boundary - {edge}


def test_round_scoped_character_and_card_flags_reset_after_passing():
    rules = synthetic()
    rules.cards.extend([card("next"), card("later")])
    rules.rounds.solo.round_flags = ["visitor", "ticket"]
    for owner, flag in ((rules.characters[0], "visitor"), (rules.cards[0], "ticket")):
        rules.selectors.append(Selector(id=flag, metric="event_count", flag=flag))
        owner.abilities = [
            Ability.model_validate(
                {
                    "trigger": "on:play_card",
                    "cond": {
                        "test": "compare",
                        "left": {"count": flag},
                        "cmp": "eq",
                        "right": 0,
                    },
                    "effect": {"op": "modifier", "target": flag, "delta": 1},
                }
            )
        ]
    g = game(SoloSpec(rules))
    deal(g, "note")
    act(g, "card", "note")
    act(g, "procedure", "decline")
    assert count(g, "visitor") == count(g, "ticket") == 1
    deal(g, "next")
    act(g, "card", "next")
    act(g, "procedure", "decline")
    assert count(g, "visitor") == count(g, "ticket") == 1
    g.state.modifiers[0]["lasting"] = 4
    act(g, "pass")
    assert count(g, "visitor") == count(g, "ticket") == 1
    act(g, "procedure", "support", "1")
    assert count(g, "visitor") == count(g, "ticket") == 0
    assert g.state.modifiers[0]["lasting"] == 4
    g.sample_chance()
    deal(g, "later")
    act(g, "card", "later")
    assert count(g, "visitor") == count(g, "ticket") == 1


def play_rules():
    rules = synthetic()
    rules.meta.icon_tags = {"spot": ["spot"]}
    rules.cards = [card("sample", ["spot"], cost=[{"op": "pay", "res": {"ore": 7}}])]
    rules.characters[0].abilities = [
        Ability.model_validate(
            ability("on:play_card", {"op": "modifier", "target": "plays", "delta": 1})
        )
    ]
    rules.selectors.extend(
        [
            Selector(id="icons", metric="owned_icons", icon="spot"),
            Selector(id="used", metric="all_used_cards", icon="spot"),
            Selector(id="events", metric="event_count", flag="plays"),
        ]
    )
    return rules


@pytest.mark.parametrize("discount", [3, 7])
def test_discounted_or_free_play_counts_once(discount):
    g = game(SoloSpec(play_rules()))
    g.state.modifiers[0]["play_card.gold_cost"] = -discount
    deal(g, "sample")
    balance = g.state.resources[0, 0]
    act(g, "card", "sample")
    assert g.state.resources[0, 0] == balance - (7 - discount)
    assert count(g, "events") == count(g, "used") == count(g, "icons") == 1
    act(g, "procedure", "install", "left")
    assert count(g, "events") == count(g, "used") == count(g, "icons") == 1


def test_bonus_draw_and_direct_install_do_not_trigger_play():
    g = game(SoloSpec(play_rules()))
    effect(g, op="draw", n=1)
    g.sample_chance()
    assert g.state.hand.sum() == 1
    assert count(g, "events") == count(g, "used") == count(g, "icons") == 0
    discarded = g.clone()
    effect(discarded, op="discard", n=1)
    act(discarded, "discard", "sample")
    assert discarded.state.discard_pile.sum() == 1
    assert count(discarded, "events") == count(discarded, "icons") == 0
    effect(g, op="install_card")
    act(g, "procedure", "from_hand", "sample")
    act(g, "procedure", "install", "left")
    assert count(g, "events") == 0
    assert count(g, "used") == count(g, "icons") == 1
