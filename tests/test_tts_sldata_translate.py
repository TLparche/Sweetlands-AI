import json

from sweetlands.tts.sldata import lua_effects


def test_mixed_placement_becomes_sequence():
    road = {"op": "place_road", "min": 0, "max": 2}
    land = {"op": "place_terrain", "min": 0, "max": 1, "types": ["t1"]}
    value = [
        {
            "op": "choice",
            "pick": 1,
            "options": [
                {"op": "mixed_placement", "terrain": land, "road": road},
                {"op": "gain", "res": {"x": 1}},
            ],
        }
    ]
    assert lua_effects(value) == [
        {
            "op": "choice",
            "pick": 1,
            "options": [
                {"op": "seq", "effects": [land, road]},
                {"op": "gain", "res": {"x": 1}},
            ],
        }
    ]


def test_other_effects_unchanged():
    value = [
        {"op": "track", "track": "t", "steps": 2},
        {"op": "manual", "note_ref": "n"},
    ]
    assert lua_effects(value) == value


def test_profile_hooks_come_from_private_hud_profile(tmp_path):
    from sweetlands.tts.sldata import profile_hooks

    assert profile_hooks(tmp_path) == []
    hook = {"match": {"guid": "abc123"}, "wrap": {"f1": "pile.move.1"}}
    (tmp_path / "tts").mkdir()
    (tmp_path / "tts" / "hud.json").write_text(
        json.dumps({"discard": {"events": {"pile.move.1": 1}, "hooks": [hook]}}),
        encoding="utf-8",
    )
    assert profile_hooks(tmp_path) == [hook]
