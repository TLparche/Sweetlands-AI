from pathlib import Path

import numpy as np
import pytest
from pydantic import TypeAdapter

from sweetlands.engine import CHANCE, Game, Procedure, Topology, Unavailable
from sweetlands.ruleset import load_ruleset
from sweetlands.ruleset.dsl import Condition, Effect

TOY = Path(__file__).parent / "fixtures" / "ruleset_toy"
EFFECT = TypeAdapter(Effect)
COND = TypeAdapter(Condition)


def setup_game(*effects, costs=(), configure=None, **kwargs):
    rules = load_ruleset(TOY)
    rules.rounds.draw = [0] * rules.rounds.count
    rules.income.clear()
    space = rules.spaces[0]
    space.rewards = list(map(EFFECT.validate_python, effects))
    space.cost = list(map(EFFECT.validate_python, costs))
    if configure:
        configure(rules)
    return Game(rules, 11, **kwargs)


def act(game, *key):
    game.apply(game.layout.encode(*key))


def use(game):
    act(game, "space", "s1", "base")


def keys(game):
    return {game.layout.decode(a) for a in game.legal_actions()}


def test_resources_expressions_sequence_and_conditions():
    game = setup_game(
        {"op": "gain", "res": {"r3": 3}},
        {"op": "gain_income", "res": {"r2": 3}},
        {"op": "pay", "res": {"r1": 2, "r3": 1}},
        {"op": "repeat", "per": "units", "effect": {"op": "diamond", "q": 3}},
        {
            "op": "if",
            "cond": {"test": "round", "number": 2},
            "then": {"op": "return_disc"},
            "else": {
                "op": "points",
                "kind": "v1",
                "q": {
                    "floor_div": [
                        {"mul": [{"max": [1, {"count": "units"}]}, {"min": [9, 5]}]},
                        3,
                    ]
                },
            },
        },
        {"op": "take_disc"},
        {"op": "return_disc"},
        {
            "op": "repeat",
            "times": 3,
            "effect": {"op": "modifier", "target": "x", "delta": -1},
        },
    )
    use(game)
    s = game.state
    assert s.resources.tolist() == [[2, 0, 2, 0]]
    assert s.income.tolist() == [[0, 4, 0, 0]]
    assert (s.diamonds[0], game.scores()[0], s.discs[0], game.modifier(0, "x")) == (
        6,
        3,
        0,
        -3,
    )
    for cmp, result in (
        ("lt", True),
        ("le", True),
        ("eq", False),
        ("ne", True),
        ("ge", False),
        ("gt", False),
    ):
        cond = {"test": "compare", "left": {"level": "path"}, "cmp": cmp, "right": 1}
        assert game.condition(0, COND.validate_python(cond)) == result
    for cond in (
        {"test": "players", "number": 1},
        {"test": "round", "number": 1},
        {"test": "holding", "resource": "r1", "at_least": 2},
        {"test": "level", "track": "path", "at_least": 0},
    ):
        assert game.condition(0, COND.validate_python(cond))


def test_multi_pick_and_paid_continuation():
    options = [{"op": "points", "kind": "v1", "q": i} for i in (1, 3, 5)]
    game = setup_game(
        {"op": "choice", "pick": 2, "options": options},
        costs=[
            {
                "op": "choice",
                "pick": 1,
                "options": [
                    {"op": "pay", "res": {"r1": 3}},
                    {"op": "pay", "res": {"r1": 1}},
                ],
            },
            {"op": "pay", "res": {"r1": 2}},
        ],
    )
    use(game)
    assert keys(game) == {("pay_choice", "1")}
    act(game, "pay_choice", "1")
    assert game.state.resources[0, 0] == 1
    act(game, "choice", "2")
    assert keys(game) == {("choice", "0"), ("choice", "1")}
    act(game, "choice", "0")
    assert game.scores().tolist() == [6]


def test_repeat_placement_min_max_free_limit_and_scopes():
    graph = Topology.from_axial((f"u{x}", x, 0) for x in range(3))
    game = setup_game(
        {"op": "place_terrain", "min": 2, "max": 3, "types": ["t1"]},
        {"op": "place_road", "min": 1, "max": 3},
        {"op": "build", "max": 1, "kinds": ["b1"]},
        {"op": "rabbit", "n": 2, "up_to": True},
        topology=graph,
    )
    act(game, "convert", "swap")
    assert ("convert", "swap") not in keys(game)
    use(game)
    assert ("stop",) not in keys(game)
    act(game, "convert", "swap")
    act(game, "terrain", "u0", "t1")
    assert ("stop",) not in keys(game)
    assert ("convert", "swap") not in keys(game)
    act(game, "terrain", "u1", "t1")
    assert ("terrain", "u0", "t1") not in keys(game)
    act(game, "stop")
    assert ("stop",) not in keys(game)
    act(game, "road", graph.edges[0][0])
    act(game, "stop")
    act(game, "build", "b1", "u1")
    assert ("convert", "swap") not in keys(game)
    act(game, "target", "u2")
    act(game, "stop")
    assert game.state.roads.sum() == 1
    assert game.state.buildings[0].tolist() == [-1, 0, -1]
    assert game.state.rabbits[0].tolist() == [False, False, True]
    assert game.state.stack[-1].kind == "TURN"


def test_card_type_discard_and_optional_draw():
    game = setup_game({"op": "discard", "n": 2}, {"op": "draw", "n": 2, "up_to": True})
    game.state.hand[0] = [2, 1]
    game.state.draw_pile.fill(0)
    use(game)
    assert keys(game) == {("discard", "stamp"), ("discard", "tilewax")}
    act(game, "discard", "stamp")
    act(game, "discard", "stamp")
    assert keys(game) == {("draw_one",), ("stop",)}
    act(game, "draw_one")
    assert game.chance_outcomes() == [(game.layout.encode("chance_card", "stamp"), 1.0)]
    game.sample_chance()
    act(game, "stop")
    assert game.state.draw_pile.tolist() == [1, 0]
    assert game.state.hand[0].tolist() == [1, 1]


def test_track_entry_rewards_overflow_and_allocation():
    def add_cost(r):
        r.tracks[0].final_entry_cost = [
            EFFECT.validate_python({"op": "pay", "res": {"r1": 1}})
        ]
        r.tracks[0].overflow = [EFFECT.validate_python({"op": "diamond", "q": 1})]

    game = setup_game(
        {
            "op": "allocate_steps",
            "steps": 2,
            "group": {"lowest_total": True},
            "tracks": ["path"],
            "unresolved": {"op": "manual", "note_ref": "tie"},
        },
        {"op": "track", "track": "path", "steps": 2, "up_to": True},
        configure=add_cost,
    )
    use(game)
    assert keys(game) == {("track", "path")}
    act(game, "track", "path")
    assert game.state.resources[0, 3] == 0
    act(game, "track", "path")
    assert game.state.resources[0].tolist() == [3, 0, 0, 3]
    act(game, "track", "path")
    act(game, "stop")
    assert game.state.tracks.tolist() == [[2]]
    assert game.state.diamonds.tolist() == [1]


def test_triggers_filters_and_collection():
    def add_abilities(r):
        from sweetlands.ruleset.models import Ability, Rule

        def ability(trigger, n, **extra):
            return Ability.model_validate(
                {
                    "trigger": trigger,
                    "effect": {"op": "points", "kind": "v1", "q": n},
                    **extra,
                }
            )

        r.rounds.count, r.rounds.draw, r.rounds.hand_floor = 1, [0], [0]
        for rules, trigger, section in [
            (r.passing, "pass", "cards"),
            (r.passing, "pass", "characters"),
            (r.scoring, "endgame", "cards"),
        ]:
            rules.append(
                Rule.model_validate(
                    {
                        "id": f"collect_{section}",
                        "trigger": trigger,
                        "effect": {
                            "op": "collect",
                            "section": section,
                            "trigger": trigger,
                        },
                    }
                )
            )
        r.cards[1].cost = []
        r.cards[1].abilities += [
            ability("on:play_card", 1),
            ability("immediate", 2),
            ability("on:audit", 4),
            ability("pass", 8),
            ability("income", 16),
            ability("endgame", 32),
            ability("pass", 64, requires_building="b1"),
        ]
        r.characters[0].abilities += [
            ability("immediate", 1),
            ability(
                "pass", 64, cond={"test": "holding", "resource": "r3", "at_least": 1}
            ),
        ]

    game = setup_game(configure=add_abilities)
    game.state.hand[0, 0] = 1
    game.state.draw_pile[0] = 0
    act(game, "card", "stamp")
    assert game.modifier(0, "m1") == game.modifier(0, "m1") == 1
    assert game.scores().tolist() == [4]
    act(game, "pass")
    assert game.is_terminal()
    assert game.scores().tolist() == [64]
    assert game.state.resources[0].tolist() == [5, 1, 0, 0]


@pytest.mark.parametrize(
    "effect",
    [
        {"op": "manual", "note_ref": "note"},
        {"op": "move_support", "actor": "player", "destination": "other_open"},
        {
            "op": "allocate_steps",
            "group": "missing",
            "steps": 1,
            "tracks": ["path"],
            "unresolved": {"op": "manual", "note_ref": "tie"},
        },
    ],
)
def test_unresolved_explicit_or_logged_without_partial_mutation(effect):
    operations = [{"op": "gain", "res": {"r4": 9}}, effect]
    game = setup_game(*operations)
    before = game.state_hash()
    with pytest.raises(NotImplementedError, match="unresolved effect"):
        use(game)
    assert before == game.state_hash()
    game = setup_game(*operations, policy="record")
    use(game)
    assert len(game.state.log) == 1 and game.state.resources[0, 3] == 9


def test_mask_rejects_unfunded_reward_and_impossible_bills():
    game = setup_game({"op": "pay", "res": {"r4": 1}})
    assert ("space", "s1", "base") not in keys(game)
    before = game.state_hash()
    with pytest.raises(Unavailable):
        use(game)
    assert before == game.state_hash()
    game = setup_game(
        costs=[{"op": "pay", "res": {"r1": 3}}, {"op": "pay", "res": {"r1": 2}}]
    )
    assert ("space", "s1", "base") not in keys(game)


def test_required_placement_and_unaffordable_options_are_masked():
    terrain = {"op": "place_terrain", "min": 3, "max": 3, "types": ["t1"]}
    choice = {"op": "choice", "pick": 1, "options": [terrain, {"op": "return_disc"}]}
    game = setup_game(choice)
    before = game.state_hash()
    assert ("space", "s1", "base") not in keys(game)
    with pytest.raises(Unavailable):
        use(game)
    assert game.state_hash() == before
    choice["options"].append({"op": "take_disc"})
    game = setup_game(choice)
    use(game)
    assert keys(game) == {("choice", "2")}
    act(game, "choice", "2")
    assert game.state.discs.tolist() == [1]


def test_payment_choice_accounts_for_the_following_effect():
    costs = [
        {
            "op": "choice",
            "pick": 1,
            "options": [
                {"op": "pay", "res": {"r1": 1}},
                {"op": "pay", "res": {"r1": 4}},
            ],
        }
    ]
    game = setup_game({"op": "pay", "res": {"r1": 2}}, costs=costs)
    use(game)
    assert keys(game) == {("pay_choice", "0")}
    act(game, "pay_choice", "0")
    assert game.state.resources[0, 0] == 1


def test_hand_floor_reserves_played_card_and_slot_policy():
    def restrict(r):
        r.rounds.hand_floor[0] = 1
        r.rounds.slot_policy = "first_open"
        r.spaces[1].opens_round = 2

    game = setup_game(configure=restrict)
    game.state.hand[0] = [1, 1]
    assert ("card", "stamp") not in keys(game)
    assert ("space", "s2", "a") not in keys(game)
    act(game, "pass")
    assert ("space", "s2", "a") in keys(game)
    assert ("space", "s2", "b") not in keys(game)


def test_chance_counts_and_depletion():
    game = setup_game(
        {"op": "draw", "n": 3}, {"op": "reveal_blocks", "decks": ["stack", "stack"]}
    )
    game.state.draw_pile[:] = [2, 1]
    use(game)
    assert dict(game.chance_outcomes()) == {
        game.layout.encode("chance_card", "stamp"): 2 / 3,
        game.layout.encode("chance_card", "tilewax"): 1 / 3,
    }
    before = game.state_hash()
    with pytest.raises(ValueError):
        game.apply_chance(game.layout.encode("pass"))
    assert game.state_hash() == before
    clone = game.clone()
    for _ in range(4):
        assert game.current_actor == CHANCE
        a = game.sample_chance()
        clone.apply_chance(a)
        assert clone.state_hash() == game.state_hash()
    assert game.state.hand[0].tolist() == [2, 1]
    assert game.state.occupancy[game.spec.slot_index["s2", "b"]] == -2
    assert not game.state.block_pile.any()
    with pytest.raises(ValueError):
        game.sample_chance()


def test_collect_has_all_fixture_ops():
    schema = EFFECT.json_schema()
    expected = set(schema["$defs"]["Effect"]["discriminator"]["mapping"])

    def ops(node):
        if isinstance(node, dict):
            if "op" in node:
                yield node["op"]
            for value in node.values():
                yield from ops(value)
        if isinstance(node, list):
            for value in node:
                yield from ops(value)

    assert set(ops(load_ruleset(TOY).model_dump(mode="json"))) == expected


def test_ongoing_conditions_and_recursive_collection():
    from sweetlands.ruleset.models import Ability

    def add(r):
        r.characters[0].abilities = [
            Ability.model_validate(a)
            for a in [
                {
                    "trigger": "ongoing",
                    "effect": {
                        "op": "if",
                        "cond": {"test": "holding", "resource": "r3", "at_least": 1},
                        "then": {"op": "modifier", "target": "x", "delta": 2},
                    },
                },
                {
                    "trigger": "on:loop",
                    "effect": {
                        "op": "collect",
                        "section": "characters",
                        "trigger": "on:loop",
                    },
                },
            ]
        ]

    game = setup_game(
        {"op": "collect", "section": "characters", "trigger": "ongoing"},
        {"op": "collect", "section": "characters", "trigger": "on:loop"},
        configure=add,
        policy="record",
    )
    assert game.modifier(0, "x") == 0
    act(game, "convert", "swap")
    assert game.modifier(0, "x") == 2
    use(game)
    assert game.modifier(0, "x") == 2
    assert game.state.log == [(0, "collect", "recursive ability")]


def test_procedure_override_and_map_input():
    class Alternative(Procedure):
        def placement_allowed(self, game, player, kind, site, item):
            return site == 1 and super().placement_allowed(
                game, player, kind, site, item
            )

        def scores(self, game):
            return game.state.diamonds.copy()

        def special(self, game, player, effect):
            assert effect.op == "move_support"
            game.state.diamonds[player] += 1

        def advance(self, game, stage, player):
            if stage == "next":
                game.state.phase = "terminal"
            else:
                super().advance(game, stage, player)

    graph = {
        "hexes": {key: {"axial": [i, 0]} for i, key in enumerate(("u", "v"))},
        "edges": {"e": {"hexes": ["u", "v"]}},
    }
    game = setup_game(
        {"op": "place_terrain", "min": 1, "max": 1, "types": ["t1"]},
        {"op": "move_support", "actor": "opponent", "destination": "vacated"},
        topology=graph,
        procedure=Alternative(free_limit=0),
    )
    use(game)
    assert keys(game) == {("terrain", "v", "t1")}
    act(game, "terrain", "v", "t1")
    assert game.is_terminal()
    np.testing.assert_array_equal(game.scores(), [1])
