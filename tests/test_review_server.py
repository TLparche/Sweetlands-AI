import itertools
import json
import shutil
from contextlib import contextmanager
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest
from PIL import Image

from sweetlands.review import files
from sweetlands.review.server import ReviewServer


def write(root, path, value):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def root(tmp_path, monkeypatch):
    data = tmp_path / "private"
    shutil.copytree(Path(__file__).parent / "fixtures/ruleset_toy", data / "ruleset")
    monkeypatch.setenv("SWEETLANDS_PRIVATE_DIR", str(data))
    return data


@contextmanager
def running(root):
    with ReviewServer(root, port=0, batch="trial") as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield Client(server)
        finally:
            server.shutdown()
            thread.join()


class Client:
    def __init__(self, server):
        self.base = server.url.split("#")[0]
        self.token = server.token

    def request(self, name, params=None, body=None, *, auth=True):
        address = self.base + name + ("?" + urlencode(params) if params else "")
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
        req = Request(address, data=body)
        if auth:
            req.add_header("X-Review-Token", self.token)
        try:
            with urlopen(req, timeout=5) as response:
                data = response.read()
                if response.headers.get_content_type() == "application/json":
                    data = json.loads(data)
                return response.status, data
        except HTTPError as exc:
            with exc:
                return exc.code, json.load(exc)

    def item(self, key):
        status, result = self.request("api/item", {"key": key})
        assert status == 200, result
        return result

    def act(self, key, action, **fields):
        return self.request(
            "api/action",
            body={
                "item": key,
                "action": action,
                "version": self.item(key)["version"],
                **fields,
            },
        )


def test_local_access_and_optional_inputs(root):
    with running(root) as client:
        assert client.base.startswith("http://127.0.0.1:")
        for path in (
            "api/items",
            "api/item",
            "api/image",
            "api/glossary",
            "api/map",
            "api/rulings",
        ):
            assert client.request(path, auth=False)[0] == 403
        assert client.request("api/action", body={}, auth=False)[0] == 403
        assert client.request("api/items")[1]["items"]
        assert client.item("resources/r1")["regions"] == []
        assert client.request("api/glossary") == (200, [])
        assert client.request("api/rulings") == (200, [])
        assert client.request("api/map", {"key": "maps/grid"})[1]["guids"] == []
        assert client.request("")[0] == 200
        for path in (
            "../outside.png",
            "/outside.png",
            "C:/outside.png",
            "ruleset/meta.json",
        ):
            assert client.request("api/image", {"path": path})[0] == 400
    assert not (root / "review").exists()


def test_edit_approve_dispute_restart(root):
    key = "resources/r1"
    with running(root) as client:
        initial = client.item(key)
        assert client.act(key, "approve")[0] == 200
        assert client.item(key)["review"]["status"] == "reviewed"
        assert (
            client.act(key, "edit", version=initial["version"], data=initial["data"])[0]
            == 409
        )
        assert client.act(key, "edit", data={"id": "r1", "label": "연습"})[0] == 200
        assert client.item(key)["review"]["status"] == "draft"
        assert client.act(key, "note", note="검토 메모")[0] == 200
        assert client.act(key, "dispute", note="  ")[0] == 400
        assert client.act(key, "dispute", note="재확인")[0] == 200
        assert client.request("api/action", body=b"{")[0] == 400
        snapshot = (root / "ruleset/resources.json").read_bytes()
        assert client.act(key, "edit", data={"id": "r1", "label": 8})[0] == 422
        assert (root / "ruleset/resources.json").read_bytes() == snapshot
    with running(root) as client:
        d = client.item(key)
        assert d["data"]["label"] == "연습"
        assert d["review"]["status"] == "disputed"
        assert d["review"]["note"] == "재확인"
    rows = [
        json.loads(s)
        for s in (root / "review/decisions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert [r["action"] for r in rows] == ["approve", "edit", "note", "dispute"]
    assert all(
        {"ts", "item", "action", "before_hash", "after_hash", "note"} <= r.keys()
        for r in rows
    )
    assert rows[0]["before_hash"] == initial["version"]
    assert all(a["after_hash"] == b["before_hash"] for a, b in itertools.pairwise(rows))
    assert rows[-1]["after_hash"] == d["version"]


def test_nested_proposals_regions_and_validation(root):
    top = "spaces/s1"
    key = top + "/slots/base"
    image = "sample.png"
    Image.new("RGB", (40, 30), "white").save(root / image)
    region = {"image": image, "box": [1, 2, 20, 18], "label": "예시"}
    write(root, "review/regions.json", {top: [region]})
    with running(root) as client:
        initial = client.item(top)["data"]
        for source, amount in (("a", 3), ("b", 4)):
            initial["slots"][0]["cost"] = [{"op": "gain", "res": {"missing": amount}}]
            write(root, f"transcription/trial/{source}/spaces.json", {"s1": initial})
        nested = client.item(key)
        assert nested["regions"] == [region]
        assert (
            client.request("api/image", {"path": image})[1]
            == (root / image).read_bytes()
        )
        assert set(nested["proposals"]) == {"a", "b"}
        assert nested["pairs"][0]["diff"] == [
            {"path": "/cost/0/res/missing", "kind": "change", "before": 3, "after": 4}
        ]
        assert client.item("cards/tilewax/abilities/0")["data"]["trigger"]
        assert client.act(top, "approve")[0] == 200
        assert client.act(key, "approve")[0] == 200
        result = client.act(
            key, "adopt", source="a", proposal_version=nested["proposal_versions"]["a"]
        )
        assert result[0] == 200 and not result[1]["validation"]["valid"]
        assert "missing" in str(result[1]["validation"]["errors"])
        assert (
            client.item(key)["review"]["status"]
            == client.item(top)["review"]["status"]
            == "draft"
        )
        assert client.item(key)["diffs"]["a"] == []


def test_glossary_and_rulings(root):
    term = {"id": "glyph", "meaning": "연습", "dsl": None, "examples": []}
    write(root, "transcription/glossary.json", [term])
    yaml = '- id: toy\n  question: "고르기"\n  candidates:\n    - "하나"\n    - "둘"\n  pages: "가"\n  provisional: "미정"\n'
    (root / "rulings.yaml").write_text(yaml, encoding="utf-8")
    with running(root) as client:
        row = client.request("api/glossary")[1][0]
        cmd = {"id": "glyph", "version": row["version"]}
        assert (
            client.request("api/action", body={**cmd, "action": "glossary_approve"})[0]
            == 200
        )
        assert client.request("api/glossary")[1][0]["approved"]
        assert (
            client.request(
                "api/action",
                body={
                    **cmd,
                    "action": "glossary_edit",
                    "meaning": "변경",
                    "dsl": {"op": "take_disc"},
                },
            )[0]
            == 200
        )
        ruling = client.request("api/rulings")[1][0]
        assert (
            client.request(
                "api/action",
                body={
                    "action": "ruling",
                    "id": "toy",
                    "choice": "둘",
                    "version": ruling["version"],
                },
            )[0]
            == 200
        )
    with running(root) as client:
        assert client.request("api/rulings")[1][0]["choice"] == "둘"
        row = client.request("api/glossary")[1][0]
        assert row["entry"]["meaning"] == "변경" and not row["approved"]
        assert (root / "rulings.yaml").read_text(encoding="utf-8") == yaml


def test_interrupted_record_recovers_once(root, monkeypatch):
    key = "resources/r1"
    with running(root) as client:
        original = files.recover

        def interrupt(private):
            journal = private / "review/transaction.json"
            if journal.exists():
                event = json.loads(journal.read_text(encoding="utf-8"))["event"]
                line = json.dumps(event, sort_keys=True, ensure_ascii=False).encode()
                (private / "review/decisions.jsonl").write_bytes(line[:12])
                raise OSError("interrupted")
            original(private)

        with monkeypatch.context() as patch:
            patch.setattr(files, "recover", interrupt)
            assert client.act(key, "approve")[0] == 500
    for _ in range(2):
        with running(root) as client:
            assert client.item(key)["review"]["status"] == "reviewed"
            events = list(files.log_records(root / "review/decisions.jsonl"))
            assert [r["action"] for r in events] == ["approve"]


def test_map_calibration_persistence(root):
    path = root / "crops/objects/tile.png"
    path.parent.mkdir(parents=True)
    Image.new("RGB", (80, 60)).save(path)
    graph = {
        "snaps": [{"Position": {"x": x, "z": z}} for x, z in [(0, 0), (1, 0), (0, 1)]],
        "snap_to_id": {"1": "h1", "2": "h2", "3": "edge"},
        "hexes": {"h1": {"axial": [-1, 0]}, "h2": {"axial": [0, 0]}},
    }
    write(root, "inventory/geometry.json", {"maps": {"tile": graph}})
    params = {"key": "maps/grid"}
    with running(root) as client:
        view = client.request("api/map", params)[1]
        assert not view["calibrated"] and view["size"] == [80, 60]
        marks = [{"hex": "h1", "pixel": [14, 18]}, {"hex": "h2", "pixel": [27, 23]}]
        cmd = {
            "action": "calibrate",
            "item": "maps/grid",
            "guid": "tile",
            "version": view["version"],
        }
        assert (
            client.request("api/action", body={**cmd, "marks": [marks[0]] * 2})[0]
            == 400
        )
        assert client.request("api/action", body={**cmd, "marks": marks})[0] == 200
    with running(root) as client:
        result = client.request("api/map", params)[1]
        assert result["calibrated"]
        assert [p["pixel"] for p in result["points"][:2]] == [m["pixel"] for m in marks]
