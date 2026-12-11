import json
import multiprocessing
import pickle
from concurrent.futures import ProcessPoolExecutor

import pytest
from pydantic import TypeAdapter

from sweetlands.engine import CHANCE
from sweetlands.engine.solo import SoloGame, SoloProcedure, SoloSpec, build_factory
from sweetlands.ruleset import Ruleset
from sweetlands.ruleset.dsl import Condition, Count, Program
from sweetlands.ruleset.models import Ability, CardPrice, Rule, Selector
from sweetlands.tts.harness import LuaHarness


def points(n):
    return {"op": "points", "kind": "live", "q": n}


def selector(key, metric, **refs):
    return dict(id=key, metric=metric, **refs)


def synthetic():
    def row(k, cost):
        return {
            "id": "row" + k,
            "building": k,
            "slots": [
                {
                    "id": "near",
                    "cost": [{"op": "pay", "res": {"ore": cost}}],
                    "rewards": [points(7)],
                },
                {
                    "id": "far",
                    "cost": [{"op": "pay", "res": {"ore": cost + 4}}],
                    "rewards": [],
                },
            ],
        }

    track = {
        "id": "line",
        "levels": [
            {"id": "a", "position": 0, "rewards": []},
            {"id": "b", "position": 1, "rewards": [points(3)], "marker": 0, "icons": 2},
            {
                "id": "c",
                "position": 2,
                "rewards": [points(8)],
                "marker": 1,
                "gate": {
                    "test": "compare",
                    "left": {"count": "posts"},
                    "cmp": "ge",
                    "right": 1,
                },
            },
        ],
        "overflow": [points(1)],
    }
    game = {
        "meta": {
            "id": "meta",
            "version": "toy",
            "players": [1],
            "color_tags": {"ink": "violet", "mix": "multi"},
        },
        "resources": [{"id": "ore"}],
        "score_kinds": [{"id": "live"}, {"id": "total"}],
        "terrain_types": [{"id": "plain"}],
        "selectors": [
            selector("town", "city_components"),
            selector("posts", "placed_buildings", building="post"),
            selector("ports", "connected_ports"),
            selector("colored", "all_used_cards", color="violet"),
        ],
        "spaces": [
            {
                "id": "work",
                "slots": [{"id": "slot", "cost": []}],
                "rewards": [{"op": "build", "kinds": ["post", "arch"], "max": 2}],
                "build_surcharge": {"ore": 1},
            }
        ],
        "personal_boards": [{"id": "mat", "rows": [row("arch", 3), row("post", 2)]}],
        "characters": [
            {
                "id": "guest",
                "board": "mat",
                "starting_resources": {"ore": 17},
                "starting_income": {},
                "starting_diamonds": 2,
                "abilities": [],
            }
        ],
        "buildings": [
            {"id": k, "category": "block", "row_cost": True, "supply": 2}
            for k in ("arch", "post")
        ],
        "tracks": [
            track,
            {
                "id": "field",
                "group": "left",
                "levels": [{"id": "b", "position": 2, "rewards": []}],
            },
            {
                "id": "ridge",
                "group": "right",
                "levels": [{"id": "b", "position": 2, "rewards": []}],
            },
        ],
        "rounds": {
            "id": "round",
            "count": 2,
            "draw": [0, 0],
            "hand_floor": [0, 0],
            "cleanup_keep": 0,
            "phases": ["start", "income", "action", "cleanup"],
            "skip_first": ["start"],
            "skip_last": ["cleanup"],
            "slot_policy": "first_open",
            "personal_disc_waives_hand_cost": True,
            "support_draws": {"token": 3},
            "solo_thresholds_exclusive": [14, 21],
            "solo": {
                "score": "total",
                "money": "ore",
                "wood": "ore",
                "iron": "ore",
                "food": "field",
                "industry": "line",
                "columns": {"left": "violet", "right": "other"},
                "wild": "multi",
                "capacity": 2,
                "install_price": 1,
                "prices": {},
                "faces": [{"terrain": "plain", "rewards": [points(4)]}],
                "rabbits": [{"position": 1, "rewards": [points(3)]}],
                "rabbit_overflow": [points(5)],
                "support": [["token"]] * 3,
                "city_kinds": 2,
            },
        },
        "support_tiles": [
            {"id": k, "category": "token", "abilities": []}
            for k in ("tau", "ups", "phi")
        ],
        "tech_tiles": [
            {"id": "lens", "abilities": [{"trigger": "on:flip", "effect": points(13)}]}
        ],
        "cards": [
            {
                "id": "note",
                "CardID": "88",
                "color": "multi",
                "icons": [],
                "cost": [],
                "abilities": [{"trigger": "immediate", "effect": points(99)}],
            }
        ],
        "maps": [
            {
                "id": "board",
                "sides": [
                    {
                        "id": "front",
                        "capitals": [(0, 0)],
                        "draw_zones": [(0, 1)],
                        "ports": [["far"]],
                        "hexes": [
                            {"id": k, "x": x, "y": y, "terrain": "plain"}
                            for k, x, y in [
                                ("near", 1, 0),
                                ("far", 2, 0),
                                ("upper", 1, 1),
                                ("isolated", 4, 1),
                            ]
                        ],
                    }
                ],
            }
        ],
        "solo_decks": [
            {
                "id": "deck",
                "cards": [
                    {"id": k, "blocks": [{"space": "work", "slot": "slot"}]}
                    for k in ("u", "v")
                ],
            }
        ],
        "income": [
            {
                "id": "block",
                "trigger": "income",
                "effect": {"op": "reveal_blocks", "decks": ["deck"]},
            }
        ],
        "passing": [
            {
                "id": "move",
                "trigger": "pass",
                "effect": {
                    "op": "move_support",
                    "actor": "player",
                    "destination": "other_open",
                },
            },
            {
                "id": "follow",
                "trigger": "pass",
                "effect": {
                    "op": "move_support",
                    "actor": "opponent",
                    "destination": "vacated",
                },
            },
        ],
        "scoring": [
            {
                "id": "end",
                "trigger": "endgame",
                "effect": {"op": "points", "kind": "total", "q": 14},
            }
        ],
    }
    game["meta"]["color_tags"]["dye"] = "other"
    return Ruleset.model_validate_json(json.dumps(game))


@pytest.fixture
def spec():
    return SoloSpec(synthetic())


def act(g, *key):
    g.apply(g.layout.encode(*key))


def keys(g):
    return {g.layout.decode(a) for a in g.legal_actions()}


def game(spec, procedure=None):
    g = SoloGame(spec, 3, procedure=procedure)
    act(g, "procedure", "support", "0")
    g.sample_chance()
    return g


def effect(g, **kwargs):
    g.effects(0, [TypeAdapter(Program).validate_python(kwargs)])
    g._pump()


def count(g, key):
    return g.quantity(0, Count(count=key))


@pytest.mark.parametrize("road_first", [False, True])
def test_map_flips_once_in_both_orders_and_connects_ports(spec, road_first):
    g = game(spec)
    spec_ = g.spec
    h = spec_.hexes["near"]
    cap = next(iter(spec_.capitals))
    e = next(iter(spec_.incident[h] & spec_.incident[cap]))
    edge = spec_.topology.edges[e][0]

    def place_road():
        effect(g, op="place_road", min=1, max=1)
        act(g, "road", edge)

    def place_tile():
        effect(g, op="place_terrain", min=1, max=1, types=["plain"])
        assert ("terrain", "isolated", "plain") not in keys(g)
        act(g, "terrain", "near", "plain")

    if road_first:
        place_road()
        place_tile()
    else:
        place_tile()
        place_road()
    assert g.state.flipped[h] and g.state.points[0, 0] == 4
    assert not g.flip_rewards(h)
    assert g.state.points[0, 0] == 4
    assert count(g, "ports") == 0
    effect(g, op="place_terrain", min=1, max=1, types=["plain"])
    act(g, "terrain", "far", "plain")
    assert count(g, "ports") == 1


def test_build_row_costs_and_delayed_rewards(spec):
    g = game(spec)
    g.state.occupancy.fill(-1)
    h = spec.hexes["near"]
    g.state.face[h] = 0
    g.state.flipped[h] = True
    g.state.eligible[:] = g.state.flipped
    act(g, "space", "work", "slot")
    act(g, "build", "post", "capital:0")
    assert g.state.points[0, 0] == 0
    assert g.state.resources[0, 0] == 14
    act(g, "build", "arch", "near")
    assert g.state.resources[0, 0] == 11
    assert g.state.points[0, 0] == 18
    assert count(g, "town") == 1
    assert g.available_slots(g._row("post"))[0].id == "far"


@pytest.mark.parametrize("charged", [False, True])
def test_bonus_build_cost_ruling_and_hash(spec, charged):
    g = game(spec, SoloProcedure(pay_bonus_build=charged))
    assert (
        g.state_hash()
        != game(spec, SoloProcedure(pay_bonus_build=not charged)).state_hash()
    )
    effect(g, op="build", kinds=["post"], max=1)
    act(g, "build", "post", "capital:0")
    assert g.state.resources[0, 0] == 17 - 2 * charged


def test_activation_draw_needs_boundary_edge_and_only_once(spec):
    g = game(spec)
    cells, edges = spec.draw_zones[0]
    h = next(h for h in cells if h not in spec.capitals)
    g.state.face[h] = 0
    touching = set().union(*(spec.edge_neighbors[e] for e in edges)) - edges
    g.state.roads[0, next(iter(touching))] = True
    g.continue_solo("zones")
    assert not g.state.active_zones[0]
    g.state.roads[0, next(iter(edges))] = True
    g.continue_solo("zones")
    g._pump()
    assert g.current_actor == CHANCE
    g.sample_chance()
    g.continue_solo("zones")
    assert g.state.active_zones[0] and g.state.hand.sum() == 1


def test_markers_barriers_icons_and_first_arrival(spec):
    g = game(spec)
    effect(g, op="activate_marker", track="line")
    effect(g, op="track", track="line", steps=1)
    act(g, "track", "line")
    act(g, "procedure", "marker", "0")
    assert g.industry_icons() == 2 and g.state.points[0, 0] == 3
    assert list(g.marker_options("line")) == [1]
    g.state.buildings[0, next(iter(spec.capitals))] = spec.index["buildings"]["post"]
    effect(g, op="track", track="line", steps=1)
    act(g, "track", "line")
    act(g, "procedure", "marker", "1")
    assert g.industry_icons() == 4 and g.state.points[0, 0] == 3
    for _ in range(2):
        effect(g, op="first_then", key="flag", first=[points(8)], later=[points(1)])
    assert g.state.points[0, 0] == 12


def test_tie_is_one_group_then_tech_flip_and_card_skip(spec):
    g = game(spec, SoloProcedure(card_effects="skip"))
    effect(
        g,
        op="allocate_steps",
        tracks=["field", "ridge"],
        group={"lowest_total": True},
        steps=2,
    )
    assert keys(g) == {("procedure", "group", "left"), ("procedure", "group", "right")}
    act(g, "procedure", "group", "right")
    assert keys(g) == {("track", "ridge")}
    act(g, "track", "ridge")
    act(g, "track", "ridge")
    effect(g, op="take_tech")
    act(g, "procedure", "tech", "lens")
    effect(g, op="take_tech")
    act(g, "procedure", "flip", "lens")
    assert ("procedure", "flip", "lens") not in keys(g)
    effect(g, op="draw", n=1)
    g.sample_chance()
    act(g, "card", "note")
    act(g, "procedure", "install", "left")
    assert g.state.tableau.sum() == 1 and count(g, "colored") == 0
    assert (0, "skip.immediate", "note") in g.state.log
    assert g.state.points[0, 0] == 13


def test_support_block_cleanup_exclusive_tiers_and_score(spec):
    g = game(spec)
    before = g.state_hash()
    assert g.score_breakdown() == {"end": 14} and int(g.scores()[0]) == 14
    assert g.state_hash() == before
    assert g.state.occupancy[0] == -2 and g.state.tokens[1] == -1
    act(g, "pass")
    act(g, "procedure", "support", "1")
    assert g.state.round == 2 and g.current_actor == CHANCE
    g.sample_chance()
    act(g, "pass")
    assert keys(g) == {("procedure", "support", "2")}
    act(g, "procedure", "support", "2")
    assert g.is_terminal() and not g.state.block_pile.any()
    assert g.score_breakdown() == {"end": 14} and g.tier() == 0
    g.state.points[0, 1] = 21
    assert g.tier() == 1
    g.state.points[0, 1] += 1
    assert g.tier() == 2


def test_extended_ops_fail_open_in_lua():
    harness = LuaHarness()
    for name in (
        "industry",
        "take_tech",
        "first_then",
        "activate_marker",
        "install_card",
        "mixed_placement",
    ):
        result = json.loads(
            harness.lua.eval(
                f'SL.json.encode(sl_require("core.effects").evaluate({{op="{name}"}}, {{}}))'
            )
        )
        assert result["unsupported"] == [name]


def test_factory_in_spawn_process():
    make_game = build_factory(synthetic(), "guest")
    original = make_game(19)
    assert (
        pickle.loads(pickle.dumps(make_game))(19).state_hash() == original.state_hash()
    )
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        remote = pool.submit(make_game, 19).result(timeout=45)
    assert remote.state_hash() == original.state_hash()


def test_rabbit_requires_food_and_building_and_uses_overflow(spec):
    g = game(spec)
    h = next(iter(spec.capitals))
    g.state.buildings[0, h] = 0
    effect(g, op="rabbit", n=1)
    assert not g.state.rabbits.any()
    g.state.tracks[0, spec.index["tracks"]["field"]] = 1
    effect(g, op="rabbit", n=2)
    act(g, "target", "capital:0")
    assert g.state.points[0, 0] == 8 and g.state.rabbits.sum() == 1


def test_grouped_placement_interleaves_and_stops(spec):
    g = game(spec)
    effect(
        g,
        op="mixed_placement",
        terrain={"op": "place_terrain", "types": ["plain"], "min": 0, "max": 2},
        road={"op": "place_road", "min": 0, "max": 2},
    )
    act(g, "procedure", "mixed", "terrain")
    act(g, "terrain", "near", "plain")
    act(g, "procedure", "mixed", "road")
    edge = next(
        e
        for e in sorted(keys(g))
        if e[0] == "road" and spec.edges[e[1]] not in spec.draw_zones[0][1]
    )
    act(g, *edge)
    assert ("procedure", "mixed", "terrain") in keys(g)
    act(g, "procedure", "decline")
    assert g.state.roads.sum() == 1


def test_second_slot_surcharge_alternative(spec):
    for each, expected in [(False, 11), (True, 10)]:
        g = game(spec, SoloProcedure(surcharge_each=each))
        g.state.occupancy.fill(-1)
        site = spec.hexes["near"]
        g.state.flipped[site] = True
        g.state.face[site] = 0
        act(g, "space", "work", "slot")
        act(g, "build", "post", "capital:0")
        act(g, "build", "arch", "near")
        assert g.state.resources[0, 0] == expected


def test_price_excludes_played_card_and_counts_starting_icons():
    rules = synthetic()
    rules.meta.icon_tags = {"spot": ["spot"]}
    rules.cards[0].icons = ["spot"]
    rules.characters[0].icons = ["spot"]
    rules.rounds.solo.prices["note"] = CardPrice(base=9, icon="spot", discount=2)
    spec = SoloSpec(rules)
    for include, expected in ((True, 1), (False, 0)):
        g = game(spec, SoloProcedure(include_wild=include))
        effect(g, op="draw", n=1)
        g.sample_chance()
        g.state.resources[0, 0] = 6
        assert ("card", "note") not in keys(g)
        g.state.resources[0, 0] = 7
        act(g, "card", "note")
        act(g, "procedure", "decline")
        assert g.state.resources[0, 0] == 0 and count(g, "colored") == expected


def test_income_program_order_activation_and_personal_disc():
    rules = synthetic()
    ability = Ability.model_validate(
        {"trigger": "income", "effect": {"op": "gain_income", "res": {"ore": 3}}}
    )
    for tile in rules.support_tiles:
        tile.abilities = [ability]
    rules.characters[0].abilities = [
        Ability.model_validate(
            {
                "trigger": "income",
                "effect": {"op": "points", "kind": "live", "q": {"count": "rate"}},
            }
        )
    ]
    rules.selectors.append(Selector(id="rate", metric="income", resource="ore"))
    rules.income.extend(
        Rule.model_validate({"id": key, "trigger": "income", "effect": effect})
        for key, effect in [
            (
                "support",
                {"op": "collect", "section": "support_tiles", "trigger": "income"},
            ),
            ("guest", {"op": "collect", "section": "characters", "trigger": "income"}),
            ("receive", {"op": "gain", "res": {"ore": {"count": "rate"}}}),
        ]
    )
    rules.spaces[0].opens_round = 2
    rules.spaces[0].slots[0].cost = [
        TypeAdapter(Program).validate_python({"op": "discard", "n": 1})
    ]
    g = game(SoloSpec(rules))
    g.state.occupancy.fill(-1)
    assert g.state.points[0, 0] == 3 and g.state.resources[0, 0] == 20
    g.state.discs[0] = 1
    assert ("procedure", "disc", "work", "slot") not in keys(g)
    act(g, "pass")
    act(g, "procedure", "support", "1")
    g.sample_chance()
    assert g.state.points[0, 0] == 9 and g.state.discs[0] == 0
    g.state.occupancy.fill(-1)
    g.state.discs[0] = 1
    assert ("space", "work", "slot") not in keys(g)
    act(g, "procedure", "disc", "work", "slot")
    assert g.state.discs[0] == 0 and g.state.occupancy[0] == 0


def test_nested_unlock_and_industry_printed_reward():
    rules = synthetic()
    row = next(r for r in rules.personal_boards[0].rows if r.building == "arch")
    row.requires = TypeAdapter(Condition).validate_python(
        {
            "test": "all",
            "conditions": [
                {"test": "holding", "resource": "ore", "at_least": 14},
                {
                    "test": "any",
                    "conditions": [
                        {"test": "level", "track": "field", "at_least": 1},
                        {
                            "test": "compare",
                            "left": {"count": "posts"},
                            "cmp": "ge",
                            "right": 1,
                        },
                    ],
                },
            ],
        }
    )
    rules.personal_boards[0].abilities = [
        Ability.model_validate({"trigger": "on:industry_left", "effect": points(11)})
    ]
    g = game(SoloSpec(rules))
    effect(g, op="build", max=1, kinds=["arch"])
    assert keys(g) == {("stop",)}
    act(g, "stop")
    g.state.tracks[0, g.spec.index["tracks"]["field"]] = 1
    effect(g, op="build", max=1, kinds=["arch"])
    assert ("build", "arch", "capital:0") in keys(g)
    act(g, "stop")
    effect(g, op="industry")
    act(g, "procedure", "group", "left")
    assert g.state.points[0, 0] == 11


def test_both_incident_tiles_flip_before_first_reward_choice():
    rules = synthetic()
    rules.rounds.solo.faces[0].rewards = [
        TypeAdapter(Program).validate_python(
            {"op": "choice", "pick": 1, "options": [points(2), points(3)]}
        )
    ]
    spec = SoloSpec(rules)
    g = game(spec)
    sites = {spec.hexes["near"], spec.hexes["far"]}
    e = next(i for i, cells in enumerate(spec.edge_cells) if cells == sites)
    g.state.roads[0, next(iter(spec.edge_neighbors[e]))] = True
    for h in sites:
        g.state.terrain[0, h] = 0
        g.state.face[h] = 0
    effect(g, op="place_road", min=1, max=1)
    act(g, "road", spec.topology.edges[e][0])
    assert g.state.stack[-1].kind == "CHOICE" and all(g.state.flipped[h] for h in sites)
    assert g.state.points[0, 0] == 0
