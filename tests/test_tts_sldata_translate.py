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
