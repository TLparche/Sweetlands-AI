import json

from test_engine_solo_rules import synthetic

from sweetlands.agents.strategy import StrategyAgent
from sweetlands.engine.solo import SoloGame, SoloSpec
from sweetlands.learn.features import Encoder
from sweetlands.learn.rollout import play


def profile(opening):
    return {
        "route": ["near", "far"],
        "characters": {"guest": {"opening": opening}},
        "rounds": [{"land": 1, "support": {}}, {"land": 2, "support": {}}],
        "spaces": {"work": "build"},
        "completion_rows": [],
        "point_weights": {},
        "conversions": {},
        "weights": {
            "opening": 30,
            "slot_cost": 1,
            "build_one": 3,
            "build": 8,
            "multi": 1,
            "stop": 1,
            "city": 3,
            "row_bonus": 1,
            "card": 2,
            "price": 0,
            "ongoing": 1,
        },
    }


def test_opening_uses_config_and_observed_board_only(tmp_path):
    game = SoloGame(synthetic(), 42)
    game.apply(game.layout.encode("procedure", "support", "0"))
    game.sample_chance()
    game.state.occupancy.fill(-1)
    previous = game.state_hash()
    for kind in ("arch", "post"):
        path = tmp_path / "policy.json"
        path.write_text(json.dumps(profile(kind)), encoding="utf8")
        agent = StrategyAgent(1, path)
        board = game.clone()
        board.state.deck_top[0] = 0
        board.state.rng.random(7)
        for state in (game.clone(), board):
            action = agent.select_game_action(state)
            assert state.layout.decode(action) == ("space", "work", "slot")
            state.apply(action)
            assert state.layout.decode(agent.select_game_action(state))[:2] == (
                "build",
                kind,
            )
    assert game.state_hash() == previous


def test_strategy_demonstrations_do_not_query_a_network():
    spec = SoloSpec(synthetic())
    ep = play(
        spec,
        Encoder(spec),
        None,
        "imitate",
        "guest",
        41,
        17,
        {"teacher_profile": profile("arch"), "shaping": True},
    )
    assert ep.rows and len(ep.potentials) == len(ep.rows)
    assert all(
        0 <= choice < len(row["actions"])
        for choice, row in zip(ep.choices, ep.rows, strict=True)
    )
