import json

import pytest
from test_engine_solo_rules import synthetic

from sweetlands.crosscheck import cli, engine_to_dump_view, from_tts_dump
from sweetlands.crosscheck.compare import compare
from sweetlands.engine.solo import SoloSpec
from sweetlands.ruleset import Ruleset
from sweetlands.tts.state_schema import StateDump


def ruleset():
    values = synthetic().model_dump(mode="json", by_alias=True)
    values["spaces"].append(
        {
            "id": "mine",
            "slots": [{"id": "spot", "cost": []}],
            "rewards": [{"op": "gain", "res": {"ore": 4}}],
        }
    )
    values["passing"].append(
        {
            "id": "flow",
            "trigger": "pass",
            "effect": {"op": "points", "kind": "live", "q": 6},
        }
    )
    return Ruleset.model_validate_json(json.dumps(values))


def snapshot(rules):
    spec = SoloSpec(rules)
    edge = next(
        k
        for k, i in spec.edges.items()
        if i
        in spec.incident[spec.hexes["near"]] & spec.incident[spec.hexes["capital:0"]]
    )
    cells = [
        {"id": ("home" if key == "capital:0" else key), "capital": i in spec.capitals}
        for key, i in spec.hexes.items()
    ]
    next(c for c in cells if c["id"] == "near").update(
        terrain="plain", flipped=True, building="post", rabbit=True
    )
    sections = {
        "players": {
            "Blue": {
                "res": {"ore": 9},
                "income": {"ore": 2},
                "points": {"dial": 8},
                "diamonds": 5,
                "hand": {"count": 0, "card_ids": []},
            }
        },
        "board": {
            "Blue": {
                "map": "board",
                "side": "front",
                "hexes": cells,
                "roads": [{"id": edge, "guid": "toy"}],
                "warnings": [],
                "flipped": ["near"],
            }
        },
        "seated": ["Blue"],
        "bindings": {
            "points": {"live": "dial"},
            "calculator": {"base": ["end"]},
            "capitals": {"home": "capital:0"},
        },
        "position": {
            "Blue": {
                "character_id": "guest",
                "passed": False,
                "tracks": {"ridge": 1, "field": 1},
                "industry": [1, 0],
                "rows": {"post": ["near"]},
                "tableau": ["note"],
                "installed": {"left": ["note"]},
                "tech_tiles": [{"id": "lens", "flipped": True}],
            }
        },
        "support": {
            "tiles": [["phi"], ["tau"], ["ups"]],
            "tokens": {"Blue": 1, "Red": 0},
        },
        "spaces": [{"id": "mine", "slots": {"spot": "occupied"}}],
        "solo": {
            "enabled": True,
            "cards": ["v"],
            "blocked": [{"space": "work", "slot": "slot"}],
        },
        "tts_score": {"Blue": {"total": 14, "base": 14}},
        "pass_score": {
            "Blue": {"round": 1, "rows": [{"id": "flow", "deltas": {"points.dial": 6}}]}
        },
        "ledger_tail": [
            {
                "round": 1,
                "seq": 1,
                "kind": "action",
                "note": "mine.spot",
                "color": "Blue",
                "deltas": {"ore": 4},
            }
        ],
    }
    return {
        "schema": "sl.tts.state/1",
        "build_id": None,
        "ruleset_hash": None,
        "round": 1,
        "seq": 1,
        "phase": "action",
        "turn_color": "Blue",
        "turn_order": ["Blue"],
        "warnings": [],
        "sections_present": list(sections),
        **sections,
    }


def test_restores_normal_decision_and_projects_physical_state():
    rules = ruleset()
    dump = snapshot(rules)
    game = from_tts_dump(dump, rules, None)
    view = engine_to_dump_view(game)
    assert view["phase"] == "action" and game.state.stack[-1].kind == "TURN"
    assert view["players"]["Blue"]["res"] == {"ore": 9}
    assert view["players"]["Blue"]["points"]["dial"] == 8
    pos = view["position"]["Blue"]
    assert pos["installed"]["left"] == pos["tableau"] == ["note"]
    assert pos["tech_tiles"] == dump["position"]["Blue"]["tech_tiles"]
    assert pos["industry"] == [1, 0] and pos["rows"]["post"] == ["near"]
    assert view["support"] == dump["support"]
    assert game.state.block_pile[game.spec.block_ids["deck", "v"]] == 0
    assert not game.state.draw_pile.any()
    assert ("space", "mine", "spot") not in [
        game.layout.decode(a) for a in game.legal_actions()
    ]
    b = view["board"]["Blue"]
    assert {k["id"] for k in b["hexes"]} == {
        k["id"] for k in dump["board"]["Blue"]["hexes"]
    }
    assert (
        b["flipped"] == ["near"]
        and b["roads"][0]["id"] == dump["board"]["Blue"]["roads"][0]["id"]
    )
    signature = game.state_hash()
    report = compare(dump, game)
    assert report["mismatches"] == []
    assert report["ledger"][0]["status"] == "행동 재생"
    assert report["score_breakdown"] == {"end": 14}
    assert game.state_hash() == game.clone().state_hash() == signature
    clone = game.clone()
    clone.apply(clone.layout.encode("pass"))
    assert clone.state_hash() != signature


def test_distinguishes_ledger_score_pass_and_placement_mismatches():
    rules = ruleset()
    dump = snapshot(rules)
    dump["ledger_tail"][0]["deltas"]["ore"] += 2
    dump["tts_score"]["Blue"]["total"] += 3
    dump["pass_score"]["Blue"]["rows"][0]["deltas"]["points.dial"] -= 1
    next(h for h in dump["board"]["Blue"]["hexes"] if h["id"] == "isolated")[
        "terrain"
    ] = "plain"
    game = from_tts_dump(dump, rules)
    report = compare(dump, game)
    mismatches = {r["item"]: r for r in report["mismatches"]}
    assert {
        "board.isolated",
        "ledger.1.ore",
        "calculator.total",
        "pass.flow.points.dial",
    } <= mismatches.keys()
    assert (
        mismatches["ledger.1.ore"]["tts"],
        mismatches["ledger.1.ore"]["engine"],
    ) == (9, 7)
    assert all(r["cause"] for r in mismatches.values())


def test_legacy_schema_hidden_hands_and_ambiguous_seats():
    rules = ruleset()
    old = snapshot(rules)
    for key in list(old["sections_present"]):
        if key != "players":
            old["sections_present"].remove(key)
            del old[key]
    old["players"]["Blue"]["hand"] = {"count": 1, "card_ids": None}
    old["round"] = old["phase"] = None
    game = from_tts_dump(StateDump.model_validate(old), rules)
    assert game.state.hand.sum() == 1 and game.state.draw_pile.sum() == 0
    assert engine_to_dump_view(game)["players"]["Blue"]["hand"] == {
        "count": 1,
        "card_ids": None,
    }
    assert game.assumptions
    old["turn_color"] = None
    old["players"]["Red"] = {}
    with pytest.raises(ValueError, match="착석"):
        from_tts_dump(old, rules)
    assert from_tts_dump(old, rules, color="blue").color == "Blue"


def test_income_checkpoint_preserves_balances_and_consumed_draws():
    values = ruleset().model_dump(mode="json", by_alias=True)
    values["selectors"].append({"id": "deal_size", "metric": "round_draw"})
    values["rounds"]["draw"] = [1, 1]
    values["income"].append(
        {
            "id": "draw",
            "trigger": "income",
            "effect": {"op": "draw", "n": {"count": "deal_size"}},
        }
    )
    rules = Ruleset.model_validate_json(json.dumps(values))
    dump = snapshot(rules)
    dump["phase"] = "income"
    dump["bindings"]["native_draw"] = True
    dump["position"]["Blue"].update(tableau=[], installed={})
    game = from_tts_dump(dump, rules)
    assert game.state.phase == "income"
    assert game.legal_actions() == [game.layout.encode("stop")]
    game.apply(game.legal_actions()[0])
    assert game.state.phase == "action" and game.state.hand.sum() == 0
    assert game.reveals() == {"deck": "v"}
    assert not game.state.block_pile[game.spec.block_ids["deck", "v"]]
    dump["phase"] = "cleanup"
    game = from_tts_dump(dump, rules)
    assert game.state.round == dump["round"] and game.state.phase == "cleanup"
    assert game.legal_actions() == [game.layout.encode("stop")]


def test_cli_modes_and_output(tmp_path, monkeypatch, capsys):
    rules = ruleset()
    dump = snapshot(rules)
    src = tmp_path / "snapshot.json"
    src.write_text(json.dumps(dump), "utf-8")
    monkeypatch.setattr(cli, "load_ruleset", lambda _: rules)
    base = ["--ruleset", str(tmp_path)]
    assert cli.main([*base, "--dump", str(src)]) == 0

    async def live(viewer):
        assert viewer == "Blue"
        return StateDump.model_validate(dump)

    monkeypatch.setattr(cli, "live_dump", live)
    assert cli.main([*base, "--live", "--viewer", "Blue"]) == 0
    assert "종료 점수" in capsys.readouterr().out
    assert cli.main([*base, "--dump", str(src), "--output", "inside.json"]) == 2
    out = tmp_path / "result.json"
    monkeypatch.setattr(cli, "report_path", lambda path: path)
    dump["tts_score"]["Blue"]["total"] = 0
    assert cli.main([*base, "--live", "--viewer", "Blue", "--output", str(out)]) == 1
    assert (
        json.loads(out.read_text("utf-8"))["mismatches"][0]["item"]
        == "calculator.total"
    )
