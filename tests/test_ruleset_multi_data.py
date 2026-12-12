import hashlib
import json
import shutil
from pathlib import Path

import pytest
from test_engine_solo_rules import synthetic

from sweetlands.ruleset.models import Ruleset
from sweetlands.ruleset.storage import format_ruleset, read_json
from sweetlands.ruleset.validation import validate
from sweetlands.tts.sldata_engine import build_engine_data

TOY = Path(__file__).parent / "fixtures" / "ruleset_toy"


def write(folder, name, data):
    (folder / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def multi(tmp_path, monkeypatch):
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(tmp_path))
    folder = shutil.copytree(TOY, tmp_path / "ruleset")
    meta = read_json(folder / "meta.json")
    write(folder, "meta", meta | {"players": [1, 2, 3, 4]})
    write(
        folder,
        "support_tiles",
        [{"id": f"chip{k}", "category": "plain", "abilities": []} for k in range(7)],
    )
    write(
        folder,
        "setup_by_players",
        [
            {
                "id": str(n),
                "players": n,
                "support_draws": {"plain": 7},
                "support": [["plain"]] * 7,
                "boards": ["west", "east"] if n > 2 else [],
                "milestone_draws": n,
                "final_draws": n,
                "solo_decks": False,
            }
            for n in range(1, 5)
        ],
    )
    write(
        folder,
        "imitation_boards",
        [{"id": "west", "spaces": ["s1"]}, {"id": "east", "spaces": ["s2"]}],
    )
    spaces = read_json(folder / "spaces.json")
    spaces[0]["rewards"] = [
        {
            "op": "copy_space",
            "targets": ["s3"],
            "require_open_slot": False,
            "require_revealed": True,
            "pay_target_cost": True,
            "apply_target_modifiers": True,
        }
    ]
    write(folder, "spaces", spaces)
    metric = {"count": "units"}
    cond = {"test": "compare", "cmp": "ge", "left": metric, "right": 17}
    write(
        folder,
        "milestones",
        [
            {"id": f"face{i}", "opposite": f"face{i ^ 1}", "condition": cond, "vp": 13}
            for i in range(12)
        ],
    )
    write(
        folder,
        "final_tiles",
        [
            {"id": str(i), "metric": metric, "neutral": i, "rank_vp": [11, 2]}
            for i in range(4)
        ],
    )
    policies = [
        {
            "kind": "turn_order",
            "starting_criterion": "draw",
            "direction": "counterclockwise",
            "next_starter": "retain",
            "use_pass_order": True,
            "variant_from_round": 1,
            "skip_passed": True,
        },
        {
            "kind": "personal_setup",
            "start": "starter",
            "direction": "clockwise",
            "picks": ["map"],
        },
        {
            "kind": "support_placement",
            "initial_order": "turn_order",
            "initial_slot": "open",
            "pass_order": "as_players_pass",
            "destination": "other_open",
            "move_after_rewards": False,
        },
        {
            "kind": "track_race",
            "tracks": [read_json(folder / "tracks.json")[0]["id"]],
            "final_reward_scope": "each_player",
            "later_pay_entry": False,
        },
        {
            "kind": "milestone_claims",
            "draw": "random_tiles_random_faces",
            "timing": "before_or_after_main",
            "repeatable": False,
            "remove_remaining_after": 2,
            "claim_counter": "player",
            "score_at": "endgame",
        },
        {
            "kind": "final_ranking",
            "draw": "random_without_replacement",
            "order": "highest_first",
            "ties": "dense",
            "neutral_ties": "neutral_first",
            "neutral_scores": False,
            "victory_tiebreak": metric,
            "share_victory_if_tied": True,
        },
    ]
    write(
        folder, "multiplayer", [p | {"id": f"rule{i}"} for i, p in enumerate(policies)]
    )
    return folder


def test_valid_multiplayer(multi):
    result = validate(multi)
    assert result["valid"], result["errors"]
    assert result["sections"]["imitation_boards"] == 2


@pytest.mark.parametrize(
    ("section", "change", "error"),
    [
        ("milestones", lambda rows: rows.pop(), "twelve distinct faces"),
        (
            "milestones",
            lambda rows: rows[0].update(opposite="face0"),
            "must point back",
        ),
        (
            "milestones",
            lambda rows: rows[0].update(opposite="face2"),
            "must point back",
        ),
        (
            "milestones",
            lambda rows: rows[0].update(opposite="void"),
            "unknown milestones",
        ),
        ("final_tiles", lambda rows: rows.pop(), "four ranking tiles"),
        (
            "final_tiles",
            lambda rows: rows[0].update(metric={"count": "void"}),
            "unknown selectors",
        ),
        (
            "setup_by_players",
            lambda rows: rows[1].update(players=1),
            "one row per player count",
        ),
        (
            "setup_by_players",
            lambda rows: rows[0].update(boards=["void"]),
            "unknown imitation_boards",
        ),
        (
            "setup_by_players",
            lambda rows: rows[0].update(support=[["missing"]]),
            "support layout",
        ),
        (
            "imitation_boards",
            lambda rows: rows[0].update(spaces=["void"]),
            "unknown spaces",
        ),
        (
            "spaces",
            lambda rows: rows[0]["rewards"][0].update(targets=["s2"]),
            "invalid copy targets",
        ),
        (
            "spaces",
            lambda rows: rows[0]["rewards"][0].update(targets=["void"]),
            "unknown spaces",
        ),
        ("multiplayer", lambda rows: rows.pop(), "one policy of each kind"),
    ],
)
def test_invalid_multiplayer(multi, section, change, error):
    rows = read_json(multi / f"{section}.json")
    change(rows)
    write(multi, section, rows)
    assert any(error in e for e in validate(multi)["errors"])


def test_meta_rejects_unsupported_player_count(multi):
    meta = read_json(multi / "meta.json")
    write(multi, "meta", meta | {"players": [5]})
    with pytest.raises(ValueError, match="players"):
        validate(multi)


@pytest.mark.parametrize("explicit", [False, True])
def test_inactive_preserves_serialized_engine_data(explicit):
    data = synthetic().model_dump(mode="json", exclude_none=True)
    if explicit:
        data.update(setup_by_players=[], imitation_boards=[], multiplayer=[])
    rules = Ruleset.model_validate_json(json.dumps(data))
    encoded = json.dumps(
        build_engine_data(rules), ensure_ascii=False, separators=(",", ":")
    ).encode()
    assert (
        hashlib.sha256(encoded).hexdigest()
        == "950394f1c6a8db99a14fc75ee9f354529323a257e3c2cfebd9d4f5f8cffb23e9"
    )


def test_empty_module_files_round_trip(tmp_path):
    folder = shutil.copytree(TOY, tmp_path / "ruleset")
    write(folder, "multiplayer", [])
    format_ruleset(folder)
    assert read_json(folder / "multiplayer.json") == []
