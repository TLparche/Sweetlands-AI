from xml.etree import ElementTree as ET


def button(parent, prefix, key, title="", **attrs):
    return ET.SubElement(
        parent,
        "Button",
        id=prefix + key,
        text=title,
        onClick="SL_hud_click",
        fontSize="14",
        colors="#DDE9EA|#EFF9F8|#A8C9C6|#819294",
        **attrs,
    )


def line(parent, prefix, key, **attrs):
    return ET.SubElement(
        parent,
        "Text",
        id=prefix + key,
        fontSize="15",
        color="#EDF4F4",
        alignment="MiddleLeft",
        **attrs,
    )


def row(parent, prefix, key, **attrs):
    return ET.SubElement(
        parent,
        "HorizontalLayout",
        id=prefix + key,
        spacing="3",
        childForceExpandWidth="false",
        **attrs,
    )


def icon(parent, prefix, key, initial):
    attrs = {"image": initial} if initial else {}
    ET.SubElement(
        parent,
        "Image",
        id=prefix + key,
        preferredWidth="25",
        preserveAspect="true",
        raycastTarget="false",
        active="false",
        **attrs,
    )
    line(parent, prefix, key + "badge", preferredWidth="25", text="◆")
