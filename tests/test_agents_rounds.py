import json
from functools import partial

import numpy as np
import pytest
from test_agents_portfolio import turn
from test_agents_strategy import profile

from sweetlands.agents.improvement import ImprovedAgent
from sweetlands.agents.rounds import RoundPlanner, _zone_gaps
from sweetlands.engine import CHANCE
from sweetlands.engine.solo import SoloGame
from sweetlands.eval import cli
from sweetlands.ruleset.dsl import Count, Number, Points, Repeat, Resources
from sweetlands.ruleset.models import Ability


def settings():
    p = profile("arch")
    p.update(
        goal_weights={"posts": 8},
        resource_weights={"ore": 1},
        stock_targets={"ore": 2},
        card_stars={"note": [3, 1]},
        install_colors={"violet": 2, "other": -1},
        discount_tile="tau",
        automation="violet",
    )
    p["weights"].update(build_deficit=0, star=2, neutral_star=1, automation=0)
    p["characters"]["guest"].update(
        goals=[{"posts": 1}, {"posts": 2}], finish_tracks=[], pass_support_round=1
    )
    for stage in p["rounds"]:
        stage.update(
            build_target=0,
            key_spaces=[],
            card_bonus=0,
            triggers=[],
            pass_card=0,
            reserve=2,
            stock_weight=1,
            next_weight=0.5,
            score_weight=1,
            site_value=1,
            hand_value=1,
            site_cap=2,
            hand_cap=2,
        )
    p["weights"]["discount_tile"] = 9
    return {
        "fixed": {"guest": "example"},
        "plans": {"example": p},
        "search": {"seconds": 1, "candidates": 4, "samples": 1},
    }


def test_search_stops_after_cleanup_and_cannot_read_real_draw_order(monkeypatch):
    game = turn()
    hidden = game.clone()
    hidden.state.rng.random(8)
    hidden.state.deck_top[0] = 0
    for state in (game, hidden):
        planner = RoundPlanner(7, settings())
        before = state.state_hash()
        policy = planner.policy(state)
        observed = []
        original = policy.round_value

        def observe(child, round_number, observed=observed, original=original):
            observed.append((round_number, child.state.round, child.state.phase))
            return original(child, round_number)

        monkeypatch.setattr(policy, "round_value", observe)
        ranked = planner.ranked_actions(state)
        assert observed and set(observed) == {(1, 1, "cleanup")}
        assert set(ranked) == set(state.legal_actions())
        if state is game:
            expected = ranked
        assert ranked == expected
        assert state.state_hash() == before


def test_second_turn_branches_use_the_same_sample_as_the_first_line(monkeypatch):
    game = turn()
    cfg = settings()
    cfg["search"]["branches"] = 2
    planner = RoundPlanner(5, cfg)
    seen = {}

    def sample(_, policy, action, seed, deadline, branch=False):
        if branch:
            assert seen[action] == seed
        else:
            seen[action] = seed
        return float(action)

    monkeypatch.setattr(planner, "_sample", sample)
    ranked = planner.ranked_actions(game)
    assert ranked[0] == max(seen)
    assert planner.stats["second_branches"] == min(2, len(seen))


def test_turn_overrides_leave_build_budget_and_samples_independent(monkeypatch):
    game = turn()
    cfg = settings()
    cfg["search"].update(turn_seconds=3, turn_samples=3, frames={"BUILD": 2})
    planner = RoundPlanner(5, cfg)
    monkeypatch.setattr("sweetlands.agents.rounds.perf_counter", lambda: 10)
    monkeypatch.setattr(
        type(planner.policy(game).decision(game)), "priority", lambda *_: 0
    )
    calls = []

    def sample(_, policy, action, seed, deadline):
        calls.append((seed, deadline))
        return 0

    monkeypatch.setattr(planner, "_sample", sample)
    planner.ranked_actions(game)
    assert len({seed for seed, _ in calls}) == 3
    assert {deadline for _, deadline in calls} == {13}
    calls.clear()
    game.state.flipped.fill(True)
    game.apply(game.layout.encode("space", "work", "slot"))
    assert game.state.stack[-1].kind == "BUILD"
    planner.ranked_actions(game)
    assert len({seed for seed, _ in calls}) == 1
    assert {deadline for _, deadline in calls} == {11}


def test_final_build_comparison_covers_distinct_kinds(monkeypatch):
    game = turn()
    game.state.round = game.rules.rounds.count
    game.state.flipped.fill(True)
    game.apply(game.layout.encode("space", "work", "slot"))
    cfg = settings()
    cfg["search"].update(frames={"BUILD": 2}, distinct_final_builds=True)
    planner = RoundPlanner(5, cfg)
    policy = planner.policy(game)
    monkeypatch.setattr(
        type(policy.decision(game)),
        "priority",
        lambda self, key: (
            {"arch": 3, "post": 2}.get(key[-2], 0) if key[0] == "build" else 0
        ),
    )
    seen = []

    def sample(_, policy, action, seed, deadline):
        seen.append(game.layout.decode(action)[:2])
        return 0

    monkeypatch.setattr(planner, "_sample", sample)
    assert (
        sum(
            game.layout.decode(a)[:2] == ("build", "arch") for a in game.legal_actions()
        )
        > 1
    )
    planner.ranked_actions(game)
    assert seen == [("build", "arch"), ("build", "post")]


def test_round_goals_saturate_and_terminal_value_is_raw():
    game = turn()
    plan = RoundPlanner(0, settings()).policy(game)
    state = game.state
    state.buildings[0].fill(-1)
    value = plan.round_value(game, 1)
    cells = list(game.spec.hexes.values())
    for h in cells[:3]:
        state.buildings[0, h] = game.spec.index["buildings"]["post"]
    state.flipped.fill(False)
    before = plan.round_value(game, 1)
    state.buildings[0, cells[2]] = -1
    assert plan.round_value(game, 1) == before
    assert before >= value + 8
    while not game.is_terminal():
        if game.current_actor == CHANCE:
            game.sample_chance()
        elif game.state.stack[-1].kind == "TURN":
            game.apply(game.layout.encode("pass"))
        else:
            game.apply(plan.select_game_action(game))
    assert plan.round_value(game, 2) == float(game.scores()[0])


def test_cash_needs_a_profitable_use_and_income_needs_another_payment():
    game = turn()
    plan = RoundPlanner(0, settings()).policy(game)
    p = plan.profile
    p.update(basics=[], income_prices={"ore": 0.4}, purchase_price=2)
    p["weights"].update(minimum_play=0, saturation=2)
    for stage in p["rounds"]:
        stage.update(income=1, score_weight=0)
    i = game.spec.index["cards"]["note"]
    game.rules.cards[i].cost.append(Resources(op="pay", res={"ore": 2}))
    game.state.hand[0, i] = 1
    game.state.stack.clear()
    assert plan.cash_demand(game, 1) == 2
    assert plan.decision(game).resource_value("ore", True) > 0
    funded = plan.round_value(game, 1)
    game.state.resources[0, 0] += 2
    assert plan.round_value(game, 1) == funded
    p["weights"]["minimum_play"] = 1000
    assert plan.cash_demand(game, 1) == 0
    game.state.round = game.rules.rounds.count
    assert plan.decision(game).resource_value("ore", True) == 0


def test_card_income_starts_with_the_next_payment():
    game = turn()
    p = RoundPlanner(0, settings()).policy(game)
    p.profile["income_prices"] = {"ore": 1}
    p.profile["rounds"][0]["income"] = 1
    p.profile["rounds"][1]["income"] = 0
    card = game.rules.cards[game.spec.index["cards"]["note"]]
    bonus = Ability(trigger="income", effect=Points(op="points", kind="live", q=3))
    for round_number, gain in ((1, 3), (2, 0)):
        game.state.round = round_number
        decision = p.decision(game)
        before = decision.card(card.id)
        card.abilities.append(bonus)
        assert decision.card(card.id) - before == gain
        card.abilities.pop()


def test_repeated_card_effect_counts_current_public_tags():
    game = turn()
    app = RoundPlanner(0, settings()).policy(game)
    app.profile["weights"]["repeat"] = 1.5
    decision = app.decision(game)
    game.state.buildings[0, 0] = game.spec.index["buildings"]["post"]
    gain = Points(op="points", kind="live", q=2)
    assert (
        decision.effect(Repeat(op="repeat", times=Count(count="posts"), effect=gain))
        == 3
    )
    assert decision.effect(Repeat(op="repeat", times=1, effect=gain)) == 2


def test_zone_needs_both_terrain_and_a_road():
    game = turn()
    cells, edges = game.spec.draw_zones[0]
    cell = next(h for h in cells if h not in game.spec.capitals)
    game.state.terrain[0, cell] = 0
    land, road = _zone_gaps(game)
    assert land[0] == 0 and road[0] > 0
    game.state.roads[0, next(iter(edges))] = True
    land, road = _zone_gaps(game)
    assert land[0] == road[0] == 0


def test_play_competes_with_spending_the_hand_on_an_open_action(monkeypatch):
    game = turn()
    game.spec.slots[0][1].cost.append(Number(op="discard", n=1))
    game.state.hand[0].fill(0)
    game.state.hand[0, game.spec.index["cards"]["note"]] = 1
    game.state.discs[0] = 0
    plan = RoundPlanner(0, settings()).policy(game)
    plan.profile["weights"].update(hand_price=1, minimum_play=0)
    decision = plan.decision(game)
    monkeypatch.setattr(type(decision), "card", lambda self, key: 5)
    assert decision.turn("card", ["note"]) == -np.inf
    game.state.discs[0] = 1
    assert plan.decision(game).turn("card", ["note"]) == 5
    plan.profile["weights"]["minimum_play"] = 6
    assert plan.decision(game).turn("card", ["note"]) == -np.inf


def test_terminal_search_can_use_round_planner_without_changing_its_sample_rng():
    planner = RoundPlanner(8, settings())
    agent = ImprovedAgent(4, base=planner, seconds=0.4)
    game = turn()
    assert agent.policy(game) is planner
    assert agent.select_game_action(game) in game.legal_actions()
    one = planner.for_sample(19, 10)
    two = planner.for_sample(19, 10)
    assert one.rng.integers(10000) == two.rng.integers(10000)
    assert planner.deadline is None
    with pytest.raises(ValueError):
        RoundPlanner(0, settings(), seconds=np.nan)


def test_paid_installation_leaves_reserved_diamonds_and_free_choice_uses_color():
    game = turn()
    plan = RoundPlanner(0, settings()).policy(game)
    plan.profile["characters"]["guest"]["finish_tracks"] = ["field", "ridge"]
    idx = game.spec.index["cards"]["note"]
    game.state.hand[0, idx] = 1
    game.apply(game.layout.encode("card", "note"))
    assert game.layout.decode(plan.select_game_action(game)) == ("procedure", "decline")
    game.state.stack[-1] = game.decision("install", idx, True)
    assert game.layout.decode(plan.select_game_action(game)) == (
        "procedure",
        "install",
        "left",
    )
    game.state.stack[-1] = game.decision("install", idx, False)
    game.state.diamonds[0] += 1
    assert game.layout.decode(plan.select_game_action(game)) == (
        "procedure",
        "install",
        "left",
    )


@pytest.mark.parametrize(
    ("name", "turn_seconds", "use_flag", "expected"),
    [
        ("round", None, True, 0.01),
        ("round-improved", None, True, 0.01),
        ("round", None, False, 0.5),
        ("round", 0.02, False, 0.02),
        ("round", 0.02, True, 0.01),
    ],
)
def test_round_policy_evaluation_entry_point(
    tmp_path, monkeypatch, name, turn_seconds, use_flag, expected
):
    config = tmp_path / "profile.json"
    profile = settings()
    if turn_seconds is not None:
        profile["search"]["turn_seconds"] = turn_seconds
    config.write_text(json.dumps(profile), encoding="utf8")
    output = tmp_path / "result.json"
    factory = partial(SoloGame, turn().spec)
    monkeypatch.setattr(
        cli, "character_factories", lambda *_: ("toy", {"guest": factory})
    )
    assert (
        cli.main(
            [
                "--agent",
                name,
                "--strategy-config",
                str(config),
                "--ruleset",
                str(tmp_path),
                *(["--decision-seconds", "0.01"] if use_flag else []),
                "--output",
                str(output),
            ]
        )
        == 0
    )
    report = json.loads(output.read_bytes())
    assert report["agent"] == name
    assert report["decision_seconds"] == expected
    assert report["overall"]["games"] == 1
