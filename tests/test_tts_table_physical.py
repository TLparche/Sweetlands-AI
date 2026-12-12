import json
import math
import random
import re
import statistics
import time
from collections import Counter

import pytest
from test_tts_table_play import Play
from test_tts_table_play import built as built_save

pytestmark = pytest.mark.private
built = built_save

OPAQUE = re.compile(
    r"\b(?:hex:|edge:|Icon[A-Z]|slot\d|inc\d|pass\d|ch\d|tech\d|[A-Z]+_[A-Z]+)"
)
PHYSICAL = {
    "support",
    "space",
    "disc",
    "discard",
    "card",
    "from_hand",
    "install",
    "road",
    "terrain",
    "build",
    "target",
    "track",
    "flip",
    "mixed",
}


def kind_for_panel(key):
    kind = key.removeprefix("procedure ").split()[0]
    return kind == "install" or kind not in PHYSICAL


def pieces(play):
    return {
        obj.memo[4:]: obj
        for obj in play.g.getObjects().values()
        if obj.memo and obj.memo.startswith("SLT/")
    }


def xy(obj):
    p = obj.getPosition()
    return p.x, p.z


def same_site(obj, point):
    assert xy(obj) == pytest.approx((point[1], point[3]), abs=0.001)


def hud_text(play):
    fields = [play.ui.getValue(play.prefix + n) for n in ("phase", "count", "score")]
    fields.extend(
        play.ui.getAttribute(play.prefix + key, "text") for key in play.options()
    )
    assert not any(OPAQUE.search(text) for text in fields if text), fields


class PhysicalPlay(Play):
    def probe(self):
        return self.h.lua.eval(
            "function() local api=sl_require('engine'); "
            "return api.restore(SL_DATA.engine,sl_require('core.json').decode(onSave()).snapshot) end"
        )()

    def act(self, key, game):
        data = self.g.SL_DATA.table
        seat = data.seats[self.color]
        board = pieces(self)
        engine = self.g.SL_DATA.engine
        api = self.g.sl_require("engine")
        stub = self.h.stub
        kind, *args = key.removeprefix("procedure ").split()
        if kind == "mixed":
            api.apply(game, key)
            inner = next(
                k for k in api.legal(game).values() if k.startswith(args[0] + " ")
            )
            return self.act(inner, game)
        if kind in {"space", "disc"}:
            pos = data.slots[args[0]][args[1]]
            if kind == "space":
                obj = stub.pull(self.color, self.g.getObjectFromGUID(data.disc_bag))
            else:
                obj = next(o for k, o in board.items() if k.startswith("reserve@"))
        elif kind == "support":
            obj, pos = board["token"], seat.support[int(args[0]) + 1]
        elif kind in {"card", "from_hand", "discard"}:
            obj = board["card@" + args[0]]
            pos = data.discard if kind == "discard" else seat.used[1]
        elif kind == "install":
            f = game.s.stack[len(game.s.stack)]
            card = engine.rules.cards[f.params[2] + 1].id
            column = next(i for i, name in data.columns.items() if name == args[0])
            p = seat.columns[column]
            obj, pos = (
                board["card@" + card],
                self.h.lua.table_from([p[1], p[2], seat.edge - data.strip / 2]),
            )
        elif kind in {"terrain", "road"}:
            supply = args[1] if kind == "terrain" else "road"
            bag = seat.supplies[supply]
            if bag:
                obj = stub.pull(self.color, self.g.getObjectFromGUID(bag))
            else:
                face = next(
                    f
                    for f in data.terrain_faces
                    if engine.rules.rounds.solo.faces[int(f) + 1].terrain == supply
                    and int(f) not in game.s.face.values()
                )
                obj = board["face@" + face]
            pos = seat.anchors[args[0]]
        elif kind == "build":
            candidates = [
                o
                for k, o in board.items()
                if k.startswith("row@" + args[0] + "@")
                or args[0] == data.lab_id
                and k.startswith("lab@")
            ]
            obj = next(o for o in candidates if not o.getLock())
            pos = seat.anchors[args[1]]
        elif kind == "target":
            obj = next(
                o
                for k, o in board.items()
                if k.startswith("rabbit@") and not o.getLock()
            )
            pos = seat.anchors[args[0]]
        elif kind == "track":
            track = args[0]
            i = engine.index.tracks[track] + 1
            api.apply(game, key)
            marker = next(
                (
                    int(k.split()[-1])
                    for k in api.legal(game).values()
                    if k.startswith("procedure marker ")
                ),
                None,
            )
            if marker is not None:
                api.apply(game, f"procedure marker {marker}")
            if track == seat.rail_id:
                marker = marker or 0
                if marker == 0 and game.s.second[i] > self.before["second"][i - 1]:
                    marker = 1
                level = (game.s.second if marker else game.s.tracks)[i]
                coords = seat.rail[str(level)]
                obj, pos = (
                    board[f"train@{marker + 1}"],
                    coords[min(len(coords), marker + 1)],
                )
            else:
                obj, pos = (
                    board["track@" + track],
                    seat.tracks[track].points[str(game.s.tracks[i])],
                )
        elif kind == "flip":
            assert stub.rotate(self.color, board["tech@" + args[0]])
            self.h.advance(64)
            return
        else:
            assert kind not in PHYSICAL
            legal = [
                k
                for k in api.legal(game).values()
                if kind_for_panel(k) and not k.startswith("convert ")
            ]
            index = legal.index(key)
            for _ in range(index // 6):
                self.click("next")
            self.click(f"pick{index % 6 + 1}")
            return
        if not obj.held_by_color:
            assert stub.pickup(self.color, obj), key
        assert len(self.g.Global.getVectorLines()) > 0, key
        guid = obj.getGUID()
        assert stub.drop(self.color, obj, pos)
        self.h.advance(64)
        if kind in {"space", "road"}:
            placed = self.g.getObjectFromGUID(guid)
            assert placed
            if kind == "space":
                assert placed.memo in {
                    f"SLT/{prefix}@{args[0]}@{args[1]}"
                    for prefix in ("pending", "disc")
                }
            else:
                assert placed.memo == "SLT/road@" + args[0]

    def positions(self, rec):
        state = rec["snapshot"]["state"]
        assert not list(self.g.SL.log.errors.values())
        board = self.check(rec)
        data, engine = self.g.SL_DATA.table, self.g.SL_DATA.engine
        seat = data.seats[self.color]
        assert board["character"].getGUID() == seat.characters[rec["character"]].guid
        for i, rule in engine.rules.score_kinds.items():
            suffix = data.points[rule.id]
            if suffix:
                obj = board["counter@" + seat.counters["points." + suffix]]
                n, limit = state["points"][i - 1], len(data.score_track) - 1
                step = (n - 1) % limit + 1 if n > 0 else 0
                same_site(obj, data.score_track[step + 1])
        for key, obj in board.items():
            if key.startswith("disc@"):
                _, space, slot = key.split("@")
                same_site(obj, data.slots[space][slot])
            if key.startswith("card@"):
                i = engine.index.cards[key[5:]]
                if state["tableau"][i] and state["installed"][i] < 0:
                    x, z = xy(obj)
                    for bounds in data.board_bounds.values():
                        left, right, bottom, top = (bounds[j] for j in range(1, 5))
                        assert (
                            x + data.card_width / 2 < left
                            or x - data.card_width / 2 > right
                            or z + data.card_height / 2 < bottom
                            or z - data.card_height / 2 > top
                        )
                    for other in data.seats.values():
                        left, right, bottom, top = (
                            other.mat_bounds[j] for j in range(1, 5)
                        )
                        assert (
                            x + data.card_width / 2 < left
                            or x - data.card_width / 2 > right
                            or z + data.card_height / 2 < bottom
                            or z - data.card_height / 2 > top
                        )
                        xs = [p[1] for p in other.anchors.values()]
                        assert x + data.card_width / 2 < min(
                            xs
                        ) or x - data.card_width / 2 > max(xs)
                elif state["installed"][i] >= 0:
                    assert obj.getLock()
                    exposed = (
                        seat.edge - obj.getPosition().z + data.card_height / 2
                    ) / data.strip
                    assert exposed >= 0.999 and exposed == pytest.approx(round(exposed))
            assert not obj.getHighlight()
        assert len(self.g.Global.getVectorLines()) == 0
        assert len(self.g.getObjectFromGUID(seat.map).getVectorLines()) == 0
        hud_text(self)


@pytest.mark.parametrize("seed", [3, 17])
def test_physical_campaign(built, seed):
    character = 0
    while True:
        play = PhysicalPlay(built, ["Green", "Brown", "Red", "Yellow"][character % 4])
        chars = play.g.SL_DATA.engine.rules.characters
        play.h.lua.eval("math.randomseed")(seed)
        hud_text(play)
        play.click("auto")
        play.click(f"pick{character + 1}")
        play.pick_side()
        play.click("start")
        rng = random.Random(seed + character)
        counts, freq, samples = Counter(), Counter(), []
        rec = play.saved()
        checked_free_panel = False
        for step in range(600):
            play.positions(rec)
            play.before = rec["snapshot"]["state"]
            if play.before["phase"] == "terminal":
                break
            game = play.probe()
            options = list(play.g.sl_require("engine").legal(game).values())

            if not checked_free_panel and any(
                k.startswith("convert ") for k in options
            ):
                assert (
                    play.ui.getAttribute(play.prefix + "exchanges", "active") == "false"
                )
                play.click("free")
                assert (
                    play.ui.getAttribute(play.prefix + "exchanges", "active") == "true"
                )
                assert (
                    play.ui.getAttribute(play.prefix + "choices", "active") == "false"
                )
                title = play.ui.getAttribute(play.prefix + "trade1", "text")
                assert title and not OPAQUE.search(title)
                play.click("free")
                assert play.saved() == rec
                checked_free_panel = True

            def kind(k):
                return k.removeprefix("procedure ").split()[0]

            candidates = [k for k in options if kind(k) in PHYSICAL]
            if not candidates:
                candidates = [k for k in options if kind(k) != "convert"]
            rng.shuffle(candidates)
            key = (
                min(candidates, key=lambda k: (counts[kind(k)], freq[k]))
                if candidates
                else "pass"
            )
            freq[key] += 1
            counts[kind(key)] += 1
            prior = rec
            start = time.perf_counter()
            play.act(key, game)
            samples.append(1000 * (time.perf_counter() - start))
            rec = play.saved()
            assert rec["keys"][len(prior["keys"])] == key
            if step == 0:
                play.click("undo")
                assert play.saved()["snapshot"] == prior["snapshot"]
                play.act(key, play.probe())
                assert play.saved()["snapshot"] == rec["snapshot"]
            if step == 9:
                play.h.save_load()
                play.bind()
                play.h.advance(64)
                assert play.saved() == rec
        assert checked_free_panel
        assert rec["snapshot"]["state"]["phase"] == "terminal"
        assert counts["space"] and counts["discard"] and counts["support"]
        print(
            f"physical character={character} seed={seed} decisions={sum(counts.values())} "
            f"gestures={sum(counts[k] for k in PHYSICAL)} median_ms={statistics.median(samples):.2f} "
            f"counts={dict(counts)}"
        )
        character += 1
        if character == len(chars):
            break


def test_foreign_and_off_table_drop(built):
    play = PhysicalPlay(built, "Green")
    play.click("pick1")
    play.pick_side()
    play.click("start")
    initial = play.saved()
    seat = play.g.SL_DATA.table.seats.Green
    obj = play.g.getObjectFromGUID(seat.token)
    origin = xy(obj)
    for color in ("Green", "Brown", "Grey"):
        play.g.Player[color].seated = color != "Grey"
        assert play.h.stub.pickup(color, obj)
        assert bool(len(play.g.Global.getVectorLines())) == (color == "Green")
        dest = (
            play.h.lua.table_from([500, 2, 500])
            if color == "Green"
            else seat.support[1]
        )
        play.h.stub.drop(color, obj, dest)
        assert play.saved() == initial and xy(obj) == origin
        assert not len(play.g.Global.getVectorLines())
        assert play.h.stub.messages[len(play.h.stub.messages)].channel == "printToColor"
    assert play.g.getObjectFromGUID(seat.map).getLock()
    assert (
        play.g.getObjectFromGUID(
            play.g.SL_DATA.table.seats.Red.supplies.road
        ).interactable
        is False
    )


def test_track_gesture_is_atomic_and_scores_wrap(built):
    play = PhysicalPlay(built, "Yellow")
    play.click("auto")
    play.click("pick1")
    play.pick_side()
    play.click("start")
    rec = play.saved()
    state = rec["snapshot"]["state"]
    data, engine = play.g.SL_DATA.table, play.g.SL_DATA.engine
    seat = data.seats[play.color]
    track = next(
        t.id
        for t in engine.rules.tracks.values()
        if seat.tracks[t.id] and seat.tracks[t.id].notes
    )
    i = engine.index.tracks[track]
    state["stack"] = [
        {
            "kind": "TRACK",
            "params": [track],
            "remaining": 2,
            "minimum": 2,
            "free_used": 0,
        }
    ]
    state["tracks"][i] = 0
    limit = len(data.score_track) - 1
    scores = [k for k, rule in engine.rules.score_kinds.items() if data.points[rule.id]]
    state["points"][scores[0] - 1] = -3
    state["points"][scores[1] - 1] = limit + 4
    play.h.call("onLoad", json.dumps(rec))
    play.h.advance(64)
    obj = play.g.getObjectFromGUID(seat.tracks[track].guid)
    before = play.saved()
    message = play.ui.getValue(play.prefix + "count")
    assert "-3" in message and str(limit + 4) in message
    for k, step in zip(scores[:2], (0, 4), strict=True):
        key = data.points[engine.rules.score_kinds[k].id]
        same_site(
            play.g.getObjectFromGUID(seat.counters["points." + key]),
            data.score_track[step + 1],
        )
    for n in (3, 2):
        assert play.h.stub.pickup(play.color, obj)
        play.h.stub.drop(play.color, obj, seat.tracks[track].points[str(n)])
        play.h.advance(64)
        if n == 3:
            assert play.saved() == before
    after = play.saved()
    assert after["snapshot"]["state"]["tracks"][i] == 2
    assert after["keys"][-2:] == ["track " + track] * 2
    assert len(after["marks"]) == len(before["marks"]) + 1
    play.click("undo")
    assert play.saved() == before
    same_site(obj, seat.tracks[track].points["0"])


def test_restore_held_supply_and_slot_calibration(built):
    from sweetlands import paths
    from sweetlands.tts.save import iter_objects, load_save

    play = PhysicalPlay(built, "Red")
    play.click("pick1")
    play.pick_side()
    play.click("start")
    data = play.g.SL_DATA.table
    bag = play.g.getObjectFromGUID(data.disc_bag)
    assert play.h.stub.pull(play.color, bag)
    initial = play.saved()
    play.h.save_load()
    play.bind()
    play.h.advance(64)
    assert play.saved() == initial
    assert not any(o.memo.startswith("SLT-pull/") for o in play.g.getObjects().values())
    assert not len(play.g.Global.getVectorLines())
    source = load_save(paths.private_path("source_save").read_bytes())
    objects = {o["GUID"]: o for _, o in iter_objects(source)}
    layout = json.loads((paths.private_dir() / "tts/table-policy.json").read_bytes())[
        "layout"
    ]
    for space in play.g.SL_DATA.engine.rules.spaces.values():
        xs = []
        for i in range(1, len(space.slots) + 1):
            slot = space.slots[i]
            p = data.slots[space.id][slot.id]
            binding = layout["slots"][space.id][slot.id]
            board = objects[binding["board"]]
            pos = board["AttachedSnapPoints"][binding["snap"] - 1]["Position"]
            tf = board["Transform"]
            a = math.radians(tf["rotY"])
            x, z = pos["x"] * tf["scaleX"], pos["z"] * tf["scaleZ"]
            assert p[1] == pytest.approx(
                tf["posX"] + x * math.cos(a) + z * math.sin(a), abs=0.001
            )
            assert p[3] == pytest.approx(
                tf["posZ"] + z * math.cos(a) - x * math.sin(a), abs=0.001
            )
            xs.append(p[1])
        assert xs == sorted(xs)
