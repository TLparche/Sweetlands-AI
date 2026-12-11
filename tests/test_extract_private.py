from collections import Counter
from pathlib import Path

import pytest

from sweetlands.extract.cards import card_index
from sweetlands.extract.geometry import build_geometry
from sweetlands.extract.images import image_index
from sweetlands.extract.inventory import inventory, read_json, resolve_roles
from sweetlands.paths import private_dir, private_path

pytestmark = pytest.mark.private


@pytest.fixture(scope="module")
def source():
    config = read_json(private_dir() / "inventory" / "role-rules.json")
    save = read_json(private_path("source_save"))
    objects = inventory(save)["objects"]
    return save, config, objects, resolve_roles(objects, config["rules"])


def test_private_roles_and_decks(source):
    save, config, _, roles = source
    expected = config["verification"]
    assert all(
        len(roles[key]) == rule["expected"] for key, rule in config["rules"].items()
    )
    cards = card_index(save)
    deck_counts = {d["guid"]: d["count"] for d in cards["decks"]}
    assert deck_counts == {roles[k][0]: v for k, v in expected["deck_counts"].items()}
    assert Counter(c["deck_guid"] for c in cards["cards"]) == deck_counts
    primary = roles[expected["primary_deck"]][0]
    ids = {str(c["card_id"]) for c in cards["cards"] if c["deck_guid"] == primary}
    assert len(ids) == expected["deck_cards"]
    sheets = {cards["by_id"][i]["sheet"] for i in ids}
    assert len(sheets) == expected["sheets"]
    assert all(
        [cards["by_id"][i]["num_width"], cards["by_id"][i]["num_height"]]
        == expected["sheet_size"]
        for i in ids
    )


def test_private_map_geometry(source):
    save, cfg, _, roles = source
    expected = cfg["geometry"]["expected"]
    verify = cfg["verification"]
    data = build_geometry(save, roles, cfg["geometry"])
    assert len(data["maps"]) == verify["maps"]
    assert len(data["boards"]) == verify["personal_boards"]
    assert all(
        len(board["snaps"]) == expected["board_snaps"]
        for board in data["boards"].values()
    )
    reference = next(iter(data["maps"].values()))
    for graph in data["maps"].values():
        assert len(graph["snaps"]) == len(graph["snap_to_id"]) == verify["map_snaps"]
        assert len(graph["hexes"]) == expected["hexes"]
        assert len(graph["edges"]) == expected["edges"]
        assert graph["edges"] == reference["edges"]
        assert graph["hexes"] == reference["hexes"]
        for i, snap in enumerate(graph["snaps"], data["snap_index_base"]):
            kind = graph["snap_to_id"][i].split(":")[0]
            tag = verify["center_tag" if kind == "hex" else "edge_tag"]
            assert tag in snap["Tags"]
        assert all(len(h["edges"]) == 6 for h in graph["hexes"].values())
        incidence = Counter()
        for key, edge in graph["edges"].items():
            incident = [h for h in edge["hexes"] if h is not None]
            incidence[len(incident)] += 1
            assert all(key in graph["hexes"][h]["edges"] for h in incident)
            if not incident:
                assert edge["hexes"] == [None, None]
            assert len(set(edge["virtual_sides"])) == len(set(edge["vertices"])) == 2
            linked = {
                e for v in edge["vertices"] for e in graph["vertices"][v]["edges"]
            }
            assert set(edge["neighbors"]) == linked - {key}
        assert [incidence[i] for i in range(3)] == expected["incidence"]


def test_private_cache_coverage(source):
    _, config, objects, _ = source
    data = image_index(objects, private_path("tts_images"))
    urls = {u for obj in objects for u in obj["image_urls"].values()}
    assert set(data["missing"]) == urls - data["images"].keys()
    assert set(data["missing"]) <= set(config["verification"]["allowed_missing"])
    assert all(
        Path(entry["path"]).is_file() and min(entry["size"]) > 0
        for entry in data["images"].values()
    )
