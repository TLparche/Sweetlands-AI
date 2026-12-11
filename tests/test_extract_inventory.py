import hashlib

import pytest

from sweetlands.extract.cards import card_index
from sweetlands.extract.inventory import candidates, inventory, resolve_roles


def test_nested_inventory_and_roles():
    leaf = {
        "GUID": "child",
        "Name": "Token",
        "Nickname": "Long Pebble",
        "GMNotes": "seat K",
        "Tags": ["Ink"],
        "LuaScript": "return 'λ'",
        "XmlUI": "<Panel/>",
        "Transform": {"posX": -2, "rotZ": 9, "scaleY": 1.25},
        "CustomMesh": {
            "DiffuseURL": "https://example.test/tint",
            "MeshURL": "mesh.obj",
        },
        "AttachedSnapPoints": [{}],
    }
    source = {
        "LuaScript": "global",
        "XmlUI": "ui",
        "ObjectStates": [
            {
                "GUID": "root",
                "ContainedObjects": [
                    {
                        "GUID": "box",
                        "States": {"3": {"GUID": "other", "ChildObjects": [leaf]}},
                    }
                ],
            }
        ],
    }
    result = inventory(source)
    assert result["global"] == {
        f"{key}_sha256": hashlib.sha256(value.encode()).hexdigest()
        for key, value in (("script", "global"), ("xml_ui", "ui"))
    }
    objects = result["objects"]
    assert [obj["guid"] for obj in objects] == ["root", "box", "other", "child"]
    child = objects[-1]
    assert child["path"] == "/ObjectStates/0/ContainedObjects/0/States/3/ChildObjects/0"
    assert child["ancestors"] == ["root", "box", "other"]
    assert child["transform"] == leaf["Transform"]
    assert child["has_xml_ui"] and child["snap_count"] == 1
    assert child["script_length"] == len(leaf["LuaScript"])
    assert child["image_urls"] == {"CustomMesh.DiffuseURL": "https://example.test/tint"}
    assert child["asset_urls"]["CustomMesh.MeshURL"] == "mesh.obj"
    match = {
        "name": "Token",
        "nickname": "Pebble$",
        "gm_notes": "^seat",
        "tags": ["ink"],
        "path": "/States/3/",
        "ancestor": "box",
        "script_sha256": hashlib.sha256(leaf["LuaScript"].encode()).hexdigest(),
    }
    assert resolve_roles(objects, {"a": {"match": match, "expected": 1}}) == {
        "a": ["child"]
    }
    with pytest.raises(ValueError, match="expected 2"):
        resolve_roles(objects, {"a": {"match": match, "expected": 2}})
    with pytest.raises(ValueError, match="unknown"):
        resolve_roles(objects, {"a": {"match": {"z": "1"}, "expected": 0}})
    assert candidates(objects + objects) == [("long pebble", 2)]


def test_sheet_lookup_and_nested_deck():
    spec = {"NumWidth": 3, "NumHeight": 2, "FaceURL": "front", "BackURL": "back"}
    save = {
        "ObjectStates": [
            {
                "Name": "Deck",
                "GUID": "deck",
                "DeckIDs": [705, 705],
                "CustomDeck": {"7": spec},
                "ContainedObjects": [
                    {
                        "GUID": g,
                        "Name": "Card",
                        "CardID": 705,
                        "Tags": ["ink"],
                        "Nickname": g,
                        "Description": "local",
                        "GMNotes": "k",
                    }
                    for g in ["token-one", "token-two"]
                ],
            }
        ]
    }
    result = card_index(save)
    assert result["by_id"]["705"] == {
        "sheet": "7",
        "cell": 5,
        "row": 1,
        "column": 2,
        "num_width": 3,
        "num_height": 2,
        "face_url": "front",
        "back_url": "back",
        "unique_back": False,
    }
    assert [card["deck_guid"] for card in result["cards"]] == ["deck", "deck"]
    assert result["cards"][0]["description"] == "local"
    assert result["decks"][0]["count"] == 2
    save["ObjectStates"][0]["ContainedObjects"][0]["CardID"] = 706
    with pytest.raises(ValueError, match="index"):
        card_index(save)
