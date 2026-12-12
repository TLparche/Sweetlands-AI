import json
import random

import pytest
from lupa.lua52 import LuaError, LuaRuntime
from test_engine_cards_effects import ability, add_ore, card
from test_engine_rules_audit_solo import special_rules
from test_engine_solo_rules import synthetic

from sweetlands.engine import CHANCE
from sweetlands.engine.interpreter import Unavailable
from sweetlands.engine.solo import SoloGame, SoloProcedure, SoloSpec
from sweetlands.engine.solo.digest import chance_keys, digest
from sweetlands.ruleset.models import Rule
from sweetlands.tts.bundle import build_bundle
from sweetlands.tts.sldata_engine import build_engine_data


class Pair:
    def __init__(self, spec):
        self.spec = spec
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(
            build_bundle({"engine": build_engine_data(spec)}, {}, entry="engine")
        )
        self.api = self.lua.eval('sl_require("engine")')
        self.json = self.lua.eval('sl_require("core.json")')
        self.data = self.lua.globals().SL_DATA.engine
        self.descriptions = [spec.layout.describe(i) for i in range(len(spec.layout))]

    def table(self, value):
        return self.lua.table_from(value, recursive=True)

    def restore(self, g):
        snapshot = self.json.encode(self.api.snapshot(g))
        return self.api.restore(self.data, self.json.decode(snapshot))

    def state(self, g):
        return json.loads(self.json.encode(self.api.digest(g)))

    def rollout(self, seed, config, *, replay=False):
        py = SoloGame(self.spec, seed, procedure=SoloProcedure(**config))
        api = self.api
        g = api.new(
            self.data,
            self.table(config),
            seed,
            self.table(py.state.support_board.tolist()),
        )
        rng = random.Random(seed)
        history = []
        replica = None
        try:
            for step in range(2000):
                expected = digest(py)
                actual = self.state(g)
                assert actual == expected
                keys = list(api.legal(g).values())
                actions = py.legal_actions()
                assert keys == sorted(self.descriptions[a] for a in actions)
                actor = (
                    None
                    if py.is_terminal()
                    else ("chance" if py.current_actor == CHANCE else 0)
                )
                assert api.actor(g) == actor
                view = api.view(g, 0)
                frame = py.state.stack[-1] if py.state.stack else None
                assert view.kind == (frame.kind if frame else "terminal")
                assert view.remaining == (frame.remaining if frame else 0)
                assert view.minimum == (frame.minimum if frame else 0)
                assert list(view.options.values()) == keys and view.warnings is not None
                if replay and replica is None and step == 3:
                    replica = self.restore(g)
                if replica is not None:
                    assert self.state(replica) == actual
                    assert list(api.legal(replica).values()) == keys
                if actor is None or step == 0:
                    assert list(api.scores(g).values()) == py.scores().tolist()
                    assert dict(api.breakdown(g).items()) == py.score_breakdown()
                if actor is None:
                    return step
                if actor == "chance":
                    pairs = [(p[1], p[2]) for p in api.chance(g).values()]
                    total = sum(w for _, w in pairs)
                    assert {k: w / total for k, w in pairs} == dict(chance_keys(py))
                    outcomes = py.chance_outcomes()
                    action = rng.choices(
                        [a for a, _ in outcomes], weights=[v for _, v in outcomes]
                    )[0]
                    apply, move = api.apply_chance, py.apply_chance
                else:
                    action = rng.choice(actions)
                    apply, move = api.apply, py.apply
                key = self.descriptions[action]
                history.append(key)
                move(action)
                apply(g, key)
                if replica is not None:
                    apply(replica, key)
            pytest.fail("rollout exceeded decision bound")
        except Exception as exc:
            exc.add_note(f"seed={seed} step={step} config={config} history={history}")
            try:
                expected, actual = digest(py), self.state(g)
            except (LuaError, ValueError, TypeError) as diagnostic_error:
                exc.add_note(f"digest comparison failed: {diagnostic_error}")
            else:
                delta = {
                    k: (expected.get(k), actual.get(k))
                    for k in expected.keys() | actual.keys()
                    if expected.get(k) != actual.get(k)
                }
                exc.add_note(f"digest differences (Python, Lua)={delta}")
            raise


@pytest.fixture(scope="module")
def toy():
    rules = special_rules()
    rules.cards = [
        card("ink's", ["dot"], abilities=[ability("immediate", add_ore(2))]),
        card("tint", ["dot"], abilities=[ability("immediate", add_ore(1))]),
        card("blank"),
    ]
    rules.rounds.solo.round_flags = ["ref"]
    rules.income.append(
        Rule.model_validate(
            {
                "id": "exercise",
                "trigger": "income",
                "effect": {
                    "op": "seq",
                    "effects": [
                        {
                            "op": "first_then",
                            "key": "ref",
                            "first": [add_ore(1)],
                            "later": [],
                        },
                        {"op": "search_cards", "icon": "dot", "n": 1},
                        {
                            "op": "mixed_placement",
                            "terrain": {
                                "op": "place_terrain",
                                "min": 0,
                                "max": 2,
                                "types": ["plain", "odd"],
                            },
                            "road": {"op": "place_road", "min": 0, "max": 2},
                        },
                        {"op": "build", "kinds": ["post"], "max": 1},
                    ],
                },
            }
        )
    )
    return Pair(SoloSpec(rules))


@pytest.mark.parametrize("mode", ["choose", "reveal"])
@pytest.mark.parametrize("policy", ["apply", "skip"])
def test_synthetic_games(toy, mode, policy):
    steps = sum(
        toy.rollout(
            seed, {"card_search": mode, "card_effects": policy}, replay=seed == 0
        )
        for seed in range(8)
    )
    print(f"lockstep toy {mode} {policy} games=8 decisions={steps}")


def test_illegal_key_and_rng_snapshot(toy):
    api = toy.api
    g = api.new(toy.data, toy.table({}), 37)
    before = toy.json.encode(api.snapshot(g))
    with pytest.raises(LuaError, match="illegal action"):
        api.apply(g, "missing")
    assert toy.json.encode(api.snapshot(g)) == before
    copy = toy.restore(g)
    saw_chance = False
    while api.actor(g) is not None:
        if api.actor(g) == "chance":
            saw_chance = True
            assert api.resolve_chance(g) == api.resolve_chance(copy)
        else:
            keys = list(api.legal(g).values())
            key = "pass" if "pass" in keys else keys[0]
            api.apply(g, key)
            api.apply(copy, key)
        assert toy.json.encode(api.snapshot(g)) == toy.json.encode(api.snapshot(copy))
    assert saw_chance


def test_divergence_reports_replay_context(toy, monkeypatch):
    original = toy.state

    def divergent(game):
        state = original(game)
        state["round"] += 1
        return state

    monkeypatch.setattr(toy, "state", divergent)
    with pytest.raises(AssertionError) as caught:
        toy.rollout(3, {})
    notes = caught.value.__notes__
    assert "seed=3 step=0" in notes[0] and "history=[]" in notes[0]
    assert "'round': (1, 2)" in notes[1]


def test_failed_required_placement_is_atomic():
    rules = synthetic()
    rules.income.clear()
    spec = SoloSpec(rules)
    required = len(spec.edges) + 1
    reward = Rule.model_validate(
        {
            "id": "oversized",
            "trigger": "immediate",
            "effect": {"op": "place_road", "min": required, "max": required},
        }
    )
    rules.spaces[0].rewards = [reward.effect]
    pair = Pair(SoloSpec(rules))
    py = SoloGame(pair.spec, 0)
    g = pair.api.new(pair.data, None, 0, pair.table(py.state.support_board.tolist()))
    first = py.legal_actions()[0]
    py.apply(first)
    pair.api.apply(g, pair.descriptions[first])
    key = next(k for k in pair.api.legal(g).values() if k.startswith("space "))
    action = py.layout.parse(key)
    assert action in py.legal_actions()
    before = pair.json.encode(pair.api.snapshot(g))
    with pytest.raises(Unavailable):
        py.apply(action)
    with pytest.raises(LuaError, match="placement sites"):
        pair.api.apply(g, key)
    assert pair.json.encode(pair.api.snapshot(g)) == before
    assert pair.state(g) == digest(py)
