from xml.etree import ElementTree as ET

from test_tts_auto_actions import button, click, pending, setup, ui
from test_tts_round_events import setup as round_table

from sweetlands.tts.sldata import hud_xml


def test_xml_visibility_icons_sequence_and_collapsed_controls():
    data = {
        "roles": {"counters": {"Blue": {}, "Red": {}}},
        "hud_rows": 2,
        "hud_options": 2,
        "hud_icons": {"track": "sl_icon_lane"},
        "round_tools": {"decks": [{}]},
        "board": {},
    }
    root = ET.fromstring("<ui>" + hud_xml(data) + "</ui>")
    assert [panel.get("visibility") for panel in root] == ["Blue", "Red"]
    for panel in root:
        prefix = "sl_" + panel.get("visibility") + "_"
        nodes = {
            el.get("id").removeprefix(prefix): el for el in panel.iter() if el.get("id")
        }
        sections = [e.get("id").removeprefix(prefix) for e in nodes["content"]]
        assert (
            sections.index("header")
            < sections.index("row1")
            < sections.index("optrow1")
        )
        assert (
            sections.index("optrow2")
            < sections.index("row2")
            < sections.index("warning")
        )
        assert (
            sections.index("warning")
            < sections.index("tools")
            < sections.index("ledger")
        )
        assert "summary" not in nodes
        assert (
            nodes["icon1"].get("image")
            == nodes["opticon1"].get("image")
            == "sl_icon_lane"
        )
        for key in (
            "row1",
            "optrow1",
            "roundinfo",
            "sourcebar",
            "breakdown",
            "solobar",
            "ledger",
        ):
            assert nodes[key].get("active") == "false"
        assert [e.get("id").removeprefix(prefix) for e in nodes["tools"]] == [
            "undo",
            "round",
            "sources",
            "mode",
            "pass",
            "history",
        ]


def test_mixed_steps_bind_buttons_by_displayed_order_and_page():
    h = setup(
        [
            {"op": "track", "track": "lane", "steps": 3},
            {"op": "choice", "pick": 1, "options": [{"op": "draw", "n": 2}]},
            {"op": "place_road", "max": 4},
        ]
    )
    h.lua.execute(
        'SL_DATA.hud_icons={lane="lane_asset",draw="deck_asset",choice="pick_asset"}'
    )
    assert ui(h, "header") == "대기 중" and ui(h, "panel", "height") == "76"
    assert ui(h, "scroll", "vertical") == ui(h, "ledger", "active") == "false"
    click(h)
    assert ui(h, "header") == "라운드 1 · 행동 · square"
    assert [ui(h, "number1"), ui(h, "item1"), ui(h, "count1")] == ["1", "lane", "×3"]
    assert ui(h, "number1", "color") != ui(h, "number2", "color")
    assert [ui(h, "item2"), ui(h, "count2")] == ["선택 대기", "×1"]
    assert [ui(h, k, "image") for k in ("icon1", "icon2", "opticon3")] == [
        "lane_asset",
        "pick_asset",
        "deck_asset",
    ]
    assert ui(h, "option3") == "draw ×2" and ui(h, "optrow1", "active") == "false"
    button(h, "less2")
    assert pending(h)["items"][0]["remaining"] == 3
    button(h, "next")
    assert [ui(h, "number1"), ui(h, "count1")] == ["3", "×4"]
    button(h, "done1")
    button(h, "less1")
    assert ui(h, "count1") == "×2"
    button(h, "done1")
    assert ui(h, "item1") == "선택 대기" and ui(h, "count1") == "×1"
    button(h, "option1")
    assert h.lua.globals().dealt == 2 and ui(h, "header") == "대기 중"
    button(h, "history")
    assert ui(h, "ledger", "active") == "true" and "square" in ui(h, "ledger")
    button(h, "history")
    assert ui(h, "panel", "height") == "76"


def test_detail_toggles_do_not_execute_income_or_change_mode():
    h = round_table()
    for control, detail in (
        ("round", "roundinfo"),
        ("sources", "sourcebar"),
        ("mode", "solo"),
    ):
        assert ui(h, detail, "active") == "false"
        button(h, control)
        assert ui(h, detail, "active") == "true"
        button(h, control)
        assert ui(h, detail, "active") == "false"
    assert h.call("SL_dumpState", "Blue").count('"kind":"income"') == 0


def test_preexisting_pending_queue_and_overflow_recover_after_collapse():
    h = setup([])
    h.lua.execute("""
        SL.actions.restore({pending={Blue={
            items={{seq=4,effect={op="track",track="lane"},remaining=2}},
            choices={{seq=3,pick=1,options={{op="draw",n=1}}}}
        }},receipts={}})
        SL.actions.refresh()
    """)
    assert ui(h, "item1") == "선택 대기" and ui(h, "item2") == "lane"
    h.lua.execute('SL.actions.warn("Blue", string.rep("notice\\n",24))')
    assert ui(h, "panel", "height") == "520"
    assert ui(h, "scroll", "vertical") == "true" and int(ui(h, "content", "height")) > 520
    h.lua.execute('SL.actions.warnings.Blue=""; SL.actions.refresh()')
    assert ui(h, "scroll", "vertical") == ui(h, "warning", "active") == "false"
