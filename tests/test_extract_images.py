import hashlib
import json

from PIL import Image

from sweetlands.extract.cli import main
from sweetlands.extract.images import cache_key
from sweetlands.extract.inventory import read_json, write_json


def test_pipeline_pixels_backs_locales_and_repeat(tmp_path, monkeypatch):
    root = tmp_path / "local"
    cache = root / "pictures"
    cache.mkdir(parents=True)
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(root))
    (root / "config.toml").write_text(
        '[paths]\nsource_save="input.json"\ntts_images="pictures"\n'
    )
    front = "https://example.test/deck?a=2"
    back = "https://example.test/reverse"
    extra = "https://example.test/second"
    missing = "https://example.test/absent"
    assert cache_key(front) == "httpsexampletestdecka2"
    sheet = Image.new("RGB", (7, 5))
    sheet.putdata([(x, y, 0) for y in range(sheet.height) for x in range(sheet.width)])
    original = cache / (cache_key(front) + ".PNG")
    sheet.save(original)
    Image.new("RGB", sheet.size, (1, 2, 3)).save(cache / (cache_key(back) + ".png"))
    Image.new("RGB", (3, 2)).save(cache / (cache_key(extra) + ".jpg"))
    deck = {
        "GUID": "box",
        "Name": "Deck",
        "DeckIDs": [200, 201, 205],
        "CustomDeck": {
            "2": {
                "FaceURL": front,
                "BackURL": back,
                "NumWidth": 3,
                "NumHeight": 2,
                "UniqueBack": True,
            }
        },
        "ContainedObjects": [
            {"CardID": i, "Name": "Card", "GUID": f"k{i}"} for i in (200, 201, 205)
        ],
    }
    board = {
        "GUID": "panel",
        "Name": "Tile",
        "Nickname": "Sample Panel",
        "CustomImage": {
            "ImageURL": "{aa}" + front + "{bb}" + extra,
            "ImageSecondaryURL": missing,
        },
    }
    write_json(root / "input.json", {"ObjectStates": [deck, board]})
    empty = {"match": {"name": "unused"}, "expected": 0}
    write_json(
        root / "inventory" / "role-rules.json",
        {
            "rules": {"m": empty, "b": empty},
            "geometry": {"map_role": "m", "board_role": "b"},
        },
    )
    terms = root / "denylist" / "terms.txt"
    terms.parent.mkdir()
    terms.write_bytes(b"retained")
    assert main(["all"]) == 0
    imgs = read_json(root / "inventory" / "images.json")
    assert imgs["missing"] == [missing]
    assert imgs["images"][front] == {"size": [7, 5], "path": str(original)}
    crops = root / "crops"
    manifest = read_json(crops / "manifest.json")
    metadata = manifest["files"]["cards/205.png"]["sources"][0]
    assert metadata == {
        "url": front,
        "box": [4, 2, 7, 5],
        "source_sha256": hashlib.sha256(original.read_bytes()).hexdigest(),
    }
    with Image.open(crops / "cards" / "205.png") as image:
        assert image.size == (3, 3)
        assert image.getpixel((0, 0)) == sheet.getpixel((4, 2))
        assert image.getpixel((2, 2)) == sheet.getpixel((6, 4))
    assert (crops / "objects" / "panel.png").read_bytes() == original.read_bytes()
    with Image.open(crops / "objects" / "panel.bb.png") as image:
        assert image.size == (3, 2) and image.format == "PNG"
    backs = [v for k, v in manifest["files"].items() if k.startswith("backs/")]
    assert len(backs) == 2
    assert any(entry["target_ids"] == ["200", "201"] for entry in backs)
    assert manifest["missing"][0]["url"] == missing

    def snapshot():
        return {
            p.relative_to(root): hashlib.sha256(p.read_bytes()).digest()
            for p in root.rglob("*")
            if p.is_file()
        }

    state = snapshot()
    for command in (
        "inventory",
        "roles",
        "geometry",
        "cards",
        "images",
        "crops",
        "candidates",
        "all",
    ):
        assert main([command]) == 0
    assert snapshot() == state
    assert terms.read_bytes() == b"retained"
    assert (
        root / "denylist" / "candidates.txt"
    ).read_text().strip() == "1\tsample panel"
    rules = root / "inventory" / "role-rules.json"
    config = json.loads(rules.read_text())
    config["rules"]["m"]["expected"] = 1
    write_json(rules, config)
    assert main(["roles"]) == 1
    assert read_json(root / "inventory" / "roles.json") == {"m": [], "b": []}
