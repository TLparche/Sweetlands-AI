import json
import pickle
from functools import partial

import numpy as np
import pytest
from test_engine_solo_rules import synthetic

from sweetlands.engine import CHANCE
from sweetlands.engine.multi import MultiGame, MultiSpec
from sweetlands.engine.multi.scoring import rank_awards
from sweetlands.env import MultiEnv
from sweetlands.ruleset import Ruleset


def rules():
    data = synthetic().model_dump(mode="json", exclude_none=True, by_alias=True)
    data["meta"]["players"] = [1, 2, 3, 4]
    data["characters"] = [
        dict(data["characters"][0], id=k) for k in ("alpha", "beta", "gamma")
    ]
    data["support_tiles"] = [
        {
            "id": f"chip{i}",
            "category": "ink",
            "abilities": [
                {
                    "trigger": "pass",
                    "effect": {"op": "points", "kind": "live", "q": i + 1},
                }
            ],
        }
        for i in range(6)
    ]
    data["setup_by_players"] = [
        {
            "id": f"layout{p}",
            "players": p,
            "support_draws": {"ink": p + 1},
            "support": [["ink"]] * (p + 1),
            "boards": ["extension"] if p >= 3 else [],
            "solo_decks": p == 1,
            "milestone_draws": 0 if p == 1 else 4,
            "final_draws": 0 if p == 1 else 1,
        }
        for p in range(1, 5)
    ]
    metric = {"count": "pets"}
    data["selectors"].append({"id": "pets", "metric": "placed_rabbits"})
    data["milestones"] = [
        {
            "id": f"goal{i}",
            "opposite": f"goal{i ^ 1}",
            "vp": 12,
            "condition": {"test": "holding", "resource": "ore", "at_least": 1},
        }
        for i in range(8)
    ]
    data["final_tiles"] = [
        {"id": "placing", "metric": metric, "neutral": 1, "rank_vp": [8, 4]}
    ]
    policies = [
        {
            "kind": "personal_setup",
            "start": "right_of_starter",
            "direction": "counterclockwise",
            "picks": ["character", "map"],
        },
        {
            "kind": "turn_order",
            "starting_criterion": "draw",
            "direction": "clockwise",
            "next_starter": "first_pass",
            "use_pass_order": False,
            "variant_from_round": 2,
            "skip_passed": True,
        },
        {
            "kind": "support_placement",
            "initial_order": "personal_setup",
            "initial_slot": "open",
            "pass_order": "as_players_pass",
            "destination": "other_open",
            "move_after_rewards": True,
        },
        {
            "kind": "milestone_claims",
            "draw": "random_tiles_random_faces",
            "timing": "before_or_after_main",
            "repeatable": True,
            "remove_remaining_after": 3,
            "claim_counter": "table",
            "score_at": "endgame",
        },
        {
            "kind": "track_race",
            "tracks": ["ridge"],
            "final_reward_scope": "first_player_per_track",
            "later_pay_entry": True,
        },
        {
            "kind": "final_ranking",
            "draw": "random_without_replacement",
            "order": "highest_first",
            "ties": "competition",
            "neutral_ties": "shared",
            "neutral_scores": False,
            "victory_tiebreak": metric,
            "share_victory_if_tied": True,
        },
    ]
    data["multiplayer"] = [entry | {"id": entry["kind"]} for entry in policies]
    data["imitation_boards"] = [{"id": "extension", "spaces": ["mirror"]}]
    fee = lambda n: {"op": "pay", "res": {"ore": n}}
    data["spaces"] = [
        {
            "id": "store",
            "slots": [{"id": "one", "cost": []}],
            "cost": [fee(5)],
            "rewards": [{"op": "points", "kind": "live", "q": 11}],
        },
        {
            "id": "mirror",
            "slots": [{"id": "one", "cost": []}],
            "cost": [fee(2)],
            "rewards": [
                {
                    "op": "copy_space",
                    "targets": ["store"],
                    "require_open_slot": False,
                    "require_revealed": True,
                    "pay_target_cost": True,
                    "apply_target_modifiers": True,
                }
            ],
        },
    ]
    data["cards"][0].update(cost=[], abilities=[])
    data["cards"] = [
        dict(data["cards"][0], id=f"note{i}", CardID=str(i + 1)) for i in range(9)
    ]
    data["income"].append(
        {"id": "deal", "trigger": "income", "effect": {"op": "draw", "n": 1}}
    )
    data["passing"].insert(
        0,
        {
            "id": "collect",
            "trigger": "pass",
            "effect": {"op": "collect", "trigger": "pass", "section": "support_tiles"},
        },
    )
    data["tracks"][-1]["levels"] = [
        {
            "id": "end",
            "position": 1,
            "rewards": [{"op": "points", "kind": "live", "q": 9}],
        }
    ]
    data["tracks"][-1]["final_entry_cost"] = [fee(3)]
    return Ruleset.model_validate_json(json.dumps(data))


def act(game, *parts):
    game.apply(game.layout.encode(*parts))


def first(game):
    game.apply(game.legal_actions()[0])


def start(players, **opts):
    game = MultiGame(rules(), 8, players, starting_player=0, **opts)
    while game.state.phase != "action":
        first(game)
    return game


def finish_turn(game):
    act(game, "procedure", "end_turn")


def pass_turn(game):
    act(game, "pass")
    first(game)
    finish_turn(game)


@pytest.mark.parametrize("variant,expected", [(False, [1, 2, 0]), (True, [1, 0, 2])])
def test_order_support_and_pass_variant(variant, expected):
    g = MultiGame(rules(), 2, 3, starting_player=0, use_pass_order=variant)
    for actor in (2, 1, 0):
        assert g.current_actor == actor
        choices = g.legal_actions()
        assert len(choices) == 4 - np.count_nonzero(g.state.tokens >= 0)
        first(g)
    while g.current_actor == CHANCE:
        g.sample_chance()
    assert g.current_actor == 0
    act(g, "space", "store", "one")
    finish_turn(g)
    assert g.current_actor == 1
    i = int(np.flatnonzero(g.state.support_tiles[1])[0])
    act(g, "pass")
    assert g.state.points[1, g.spec.index["score_kinds"]["live"]] == i + 1
    assert all(
        int(g.layout.decode(a)[-1]) not in g.state.tokens for a in g.legal_actions()
    )
    first(g)
    finish_turn(g)
    assert g.current_actor == 2
    act(g, "space", "mirror", "one")
    first(g)
    finish_turn(g)
    assert g.current_actor == 0
    pass_turn(g)
    assert g.current_actor == 2
    pass_turn(g)
    while g.state.phase != "action":
        first(g)
    assert g.state.round == 2 and g.state.order.tolist() == expected
    assert g.current_actor == expected[0] and not g.state.passed.any()


def test_copy_cost_modifiers_and_occupancy():
    g = start(3)
    s = g.state
    ore = g.spec.index["resources"]["ore"]
    act(g, "space", "store", "one")
    finish_turn(g)
    s.modifiers[1]["space.store.ore_cost"] = -2
    s.resources[1, ore] = 4
    copy = g.layout.encode("space", "mirror", "one")
    assert copy not in g.legal_actions()
    s.resources[1, ore] += 1
    g.apply(copy)
    act(g, "procedure", "copy", "store")
    assert s.resources[1, ore] == 0 and s.points[1, 0] == 11
    assert s.occupancy[g.spec.slot_index["store", "one"]] == 0
    assert s.occupancy[g.spec.slot_index["mirror", "one"]] == 1
    effect = g.rules.spaces[g.spec.index["spaces"]["mirror"]].rewards[0]
    s.resources[1, ore] = 3
    assert list(g.copy_targets(effect))
    assert not list(
        g.copy_targets(effect.model_copy(update={"apply_target_modifiers": False}))
    )
    assert not list(
        g.copy_targets(effect.model_copy(update={"require_open_slot": True}))
    )
    assert list(g.copy_targets(effect.model_copy(update={"pay_target_cost": False})))


def claim(game):
    game.apply(
        next(
            a
            for a in game.legal_actions()
            if game.layout.decode(a)[:2] == ("procedure", "claim")
        )
    )


def test_claim_window_and_third_removal():
    g = start(2)
    before = g.state.points.copy()
    claim(g)
    act(g, "pass")
    first(g)
    claim(g)
    finish_turn(g)
    assert g.current_actor == 1
    claim(g)
    assert not g.state.open_milestones.any()
    assert sorted(g.state.owners[g.state.owners >= 0]) == [0, 0, 1]
    assert (g.state.points[:, 1] == before[:, 1]).all()
    while not g.is_terminal():
        if g.state.phase == "action" and g.state.stack[-1].params == ("after",):
            finish_turn(g)
        elif g.state.phase == "action" and g.state.stack[-1].kind == "TURN":
            act(g, "pass")
        else:
            first(g)
    np.testing.assert_array_equal(
        g.scores(),
        g.state.breakdown.sum(axis=1) + g.state.tile_scores.sum(axis=1) + [24, 12],
    )


def test_track_entry_later_player_pays_without_reward():
    g = start(2)
    for player in range(2):
        g.state.turn = player
        g._move_marker("ridge", 0)
        g._pump()
    assert g.state.tracks[:, g.spec.index["tracks"]["ridge"]].tolist() == [1, 1]
    assert g.state.points[:, 0].tolist() == [9, 0]
    assert g.state.resources[:, 0].tolist() == [14, 14]


@pytest.mark.parametrize(
    "values,mode,expected",
    [
        ([3, 3, 2], "shared", [8, 8, 0]),
        ([4, 2, 2], "shared", [8, 4, 4]),
        ([1, 1, 0], "shared", [8, 8, 0]),
        ([1, 1, 0], "neutral_first", [4, 4, 0]),
        ([2, 1, 0], "player_first", [8, 4, 0]),
        ([0, 0, 0], "shared", [4, 4, 4]),
    ],
)
def test_rank_with_neutral(values, mode, expected):
    g = start(3)
    assert (
        rank_awards(
            values, g.rules.final_tiles[0], g.spec.policies["final_ranking"], mode
        )
        == expected
    )


def test_rabbit_tiebreak_and_joint_winners():
    g = start(3)
    g.state.stack.clear()
    g.state.phase = "terminal"
    assert g.winners() == (0, 1, 2)
    g.state.rabbits[1:, 0] = True
    assert g.winners() == (1, 2)
    g.state.rabbits[2, 1] = True
    assert g.winners() == (2,)


def test_confirmed_shared_rank_overrides_older_data():
    r = rules()
    ranking = next(p for p in r.multiplayer if p.kind == "final_ranking")
    ranking.neutral_ties = "neutral_first"
    for options, expected in (
        ({}, [8, 0]),
        ({"neutral_ties": "neutral_first"}, [4, 0]),
    ):
        g = MultiGame(r, 3, 2, **options)
        g.state.rabbits[0, 0] = True
        assert g.scored_state().tile_scores[:, 0].tolist() == expected


def test_new_character_enables_four_distinct_seats():
    r = rules()
    r.characters.append(r.characters[0].model_copy(update={"id": "delta"}))
    g = MultiGame(r, 1, 4)
    assert len(set(g.state.characters)) == g.players
    for _ in range(400):
        if g.is_terminal():
            break
        legal = g.legal_actions()
        g.apply(next((a for a in legal if g.layout.decode(a) == ("pass",)), legal[0]))
    assert g.is_terminal() and g.winners()


def test_duplicate_validation_and_hidden_information():
    r = rules()
    with pytest.raises(ValueError, match="too few"):
        MultiGame(r, 9, 4)
    with pytest.raises(ValueError, match="duplicate"):
        MultiGame(r, 9, 2, characters=("alpha", "alpha"))
    g = MultiGame(r, 9, 4, allow_duplicate_characters=True)
    assert g.current_actor == CHANCE and len(g.chance_outcomes()) == 4
    g.apply_chance(g.layout.encode("procedure", "starter", "2"))
    assert g.current_actor == 1
    while g.state.phase != "action":
        first(g)
    view = g.observe(2)
    assert (
        "deck_top" not in view and "draw_pile" not in view and "table_hand" not in view
    )
    assert view["hand"].shape == (len(g.rules.cards),)
    fork = g.clone()
    fork.state.hand[[0, 1]] = fork.state.hand[[1, 0]]
    fork.state.deck_top[0] = 4
    for key, value in view.items():
        np.testing.assert_equal(value, fork.observe(2)[key])
    assert not g.observe(0)["action_mask"].any()


def test_environment_clone_and_chance():
    spec = MultiSpec(rules(), 2)
    env = MultiEnv(partial(MultiGame, spec))
    clone = env.clone()
    assert next(env.agent_iter()) == CHANCE
    env.step(None)
    clone.apply(clone.legal_actions()[0])
    assert clone.game.state is not env.game.state
    assert np.array_equal(
        env.legal_mask(), env.observe(env.agent_selection)["action_mask"]
    )
    env.reset(7)
    assert env.agent_selection == CHANCE


def test_serialized_game_keeps_board_views_and_rule_identity():
    r = rules()
    g = MultiGame(r, 4, 3)
    r.multiplayer[0].direction = "clockwise"
    assert g.spec.policies["personal_setup"].direction == "counterclockwise"
    restored = pickle.loads(pickle.dumps(g))
    assert restored.state_hash() == g.state_hash()
    restored.state.turn = 2
    restored.state.personal.flipped[0] = True
    assert restored.state.flipped[2, 0] and not restored.state.flipped[0, 0]
    assert not g.state.flipped.any()
