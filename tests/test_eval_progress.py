import json
from functools import partial

from test_engine_cards_effects import card, deal
from test_engine_solo_rules import game, synthetic

from sweetlands.engine.solo import SoloGame, SoloSpec
from sweetlands.eval.common import save_episodes
from sweetlands.eval.harness import evaluate
from sweetlands.eval.progress import Progress
from sweetlands.ruleset.models import Rule, Slot


def test_pass_captures_rewards_before_next_income_and_separates_cleanup():
    rules = synthetic()
    rules.cards.extend([card("a"), card("b")])
    rules.passing.insert(
        0,
        Rule.model_validate(
            {
                "id": "bonus",
                "trigger": "pass",
                "effect": {"op": "gain", "res": {"ore": 5}},
            }
        ),
    )
    g = game(SoloSpec(rules))
    progress = Progress(g)
    for k in ("a", "b"):
        deal(g, k)
    progress.step(g, g.layout.encode("pass"))
    progress.step(g, g.layout.encode("procedure", "support", "1"))
    assert progress.rounds["1"]["holding.ore"] == 22
    for k in ("a", "b"):
        progress.step(g, g.layout.encode("discard", k))
    while g.state.phase != "action":
        progress.step(g)
    progress.step(g, g.layout.encode("pass"))
    result = progress.finish(g)
    assert result["rounds"]["1"]["round.discard.cleanup"] == 2
    assert result["rounds"]["2"]["round.discard.cleanup"] == 0
    assert result["final"]["discard.cleanup"] == 2
    assert result["rounds"]["1"]["turns"] == 1
    assert result["rounds"]["1"]["actions"] == 0
    assert result["rounds"]["1"]["tech_round.lens"] is None


def test_observation_preserves_seeded_results_and_jsonl(tmp_path):
    spec = SoloSpec(synthetic())
    factories = {"guest": partial(SoloGame, spec, character="guest")}
    results = [
        evaluate(
            factories, [9, 12], ruleset_hash=spec.ruleset_hash, record_progress=record
        )
        for record in (False, True)
    ]
    before, after = results
    assert "progress" not in before["overall"]
    for a, b in zip(before["episodes"], after["episodes"], strict=True):
        assert all(a[k] == b[k] for k in ("score", "state_hash", "decisions"))
        assert list(b["progress"]["rounds"]) == ["1", "2"]
    final = after["overall"]["progress"]["final"]
    assert final["score"]["mean"] == after["overall"]["mean"]
    assert final["score"]["quantiles"] == after["overall"]["quantiles"]
    path = tmp_path / "episodes.jsonl"
    save_episodes(path, after["episodes"])
    assert [json.loads(line) for line in path.read_text().splitlines()] == after[
        "episodes"
    ]


def test_blocked_slot_and_free_discard_are_counted_separately():
    rules = synthetic()
    rules.cards.extend([card("fee"), card("trade"), card("play")])
    discard = {"op": "discard", "n": 1}
    rules.spaces[0].slots.append(Slot.model_validate({"id": "next", "cost": [discard]}))
    rules.conversions.append(
        Rule.model_validate(
            {
                "id": "swap",
                "trigger": "on:free_action",
                "cost": [discard],
                "effect": {"op": "gain", "res": {"ore": 1}},
            }
        )
    )
    g = game(SoloSpec(rules))
    progress = Progress(g)
    for key in ("fee", "trade", "play"):
        deal(g, key)
    for action in [
        ("convert", "swap"),
        ("discard", "trade"),
        ("space", "work", "next"),
        ("discard", "fee"),
        ("stop",),
        ("card", "play"),
        ("procedure", "install", "left"),
    ]:
        progress.step(g, g.layout.encode(*action))
    row = progress.snapshot(g)
    assert row["blocked_second_slot"] == row["second_slot"] == 1
    assert row["discard.cost"] == row["discard.free"] == 1 and row["discard.other"] == 0
    assert row["played"] == row["automated.violet"] == 1
    assert row["turns"] == 3 and row["actions"] == 2
