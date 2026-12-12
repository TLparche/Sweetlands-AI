from xml.etree import ElementTree as ET

from .hud_layout import button, icon, line, row

PAGE_SIZE = 6


def table_xml(data):
    panels = []
    initial = next(iter(data["icons"].values()), None)
    for color in sorted(data["seats"]):
        p = f"table_{color}_"
        panel = ET.Element(
            "Panel",
            id=p + "panel",
            visibility=color,
            rectAlignment="UpperRight",
            offsetXY="-12 -84",
            width="430",
            height="365",
            color="#13272CF4",
        )
        box = ET.SubElement(
            panel,
            "VerticalLayout",
            spacing="4",
            padding="9 9 8 8",
            childForceExpandHeight="false",
        )
        line(box, p, "phase", preferredHeight="32", fontStyle="Bold")
        line(box, p, "count", preferredHeight="25")
        for n in range(1, PAGE_SIZE + 1):
            strip = row(box, p, f"row{n}", preferredHeight="31")
            line(strip, p, f"n{n}", preferredWidth="28")
            icon(strip, p, f"icon{n}", initial)
            button(
                strip,
                p,
                f"pick{n}",
                flexibleWidth="1",
                onMouseEnter="SL_table_hover",
                onMouseExit="SL_table_leave",
            )
        line(
            box,
            p,
            "score",
            active="false",
            preferredHeight="192",
            resizeTextForBestFit="true",
        )
        bar = row(box, p, "nav", preferredHeight="30")
        for key, label in (
            ("prev", "이전"),
            ("next", "다음"),
            ("auto", "필수 자동"),
            ("undo", "되돌리기"),
            ("start", "시작"),
        ):
            button(bar, p, key, label, flexibleWidth="1")
        for b in panel.iter("Button"):
            b.set("onClick", "SL_table_click")
        panels.append(ET.tostring(panel, encoding="unicode"))
    return "\n".join(panels)
