import json

from pydantic import TypeAdapter
from test_engine_cards_effects import ability, add_ore, card, deal
from test_engine_rules_audit_progress import ready_site
from test_engine_solo_rules import game, synthetic
from test_lua_engine_lockstep import Pair

from sweetlands.engine.solo import SoloProcedure, SoloSpec
from sweetlands.engine.solo.digest import digest
from sweetlands.ruleset.dsl import Program
from sweetlands.ruleset.models import Selector


def test_card_rows_payment_and_colors_in_lockstep():
    rules = synthetic()
    columns = rules.rounds.solo.columns
    columns["middle"] = "blue"
    for group, color in columns.items():
        for metric in ("all_used_cards", "automated_cards"):
            rules.selectors.append(
                Selector(id=group + metric, metric=metric, color=color)
            )
    rules.cards = [
        card(
            "sample",
            color=rules.rounds.solo.wild,
            abilities=[
                ability(
                    "immediate", {"op": "build", "kinds": ["post", "arch"], "max": 2}
                ),
                ability("immediate", {"op": "place_road", "min": 1, "max": 1}),
            ],
        )
    ]
    rules.maps[0].sides[0].capital_rewards = [
        TypeAdapter(Program).validate_python(add_ore(5))
    ]
    py = game(SoloSpec(rules), SoloProcedure(pay_bonus_build=True))
    near = ready_site(py, "near")
    deal(py, "sample")
    py.state.resources[0, 0] = 3
    pair = Pair(py.spec)
    lua = pair.api.new(pair.data, pair.table({"pay_bonus_build": True}), 3)
    snapshot = pair.api.snapshot(lua)
    snapshot.state = pair.json.decode(json.dumps(digest(py)))
    lua = pair.api.restore(pair.data, snapshot)

    def step(*key):
        action = py.layout.encode(*key)
        assert pair.descriptions[action] in pair.api.legal(lua).values()
        py.apply(action)
        pair.api.apply(lua, pair.descriptions[action])
        assert pair.state(lua) == digest(py)
        assert list(pair.api.legal(lua).values()) == sorted(
            pair.descriptions[a] for a in py.legal_actions()
        )

    step("card", "sample")
    step("procedure", "ability", "1")
    edge = min(py.spec.incident[near] & py.spec.start_edges)
    step("road", py.spec.topology.edges[edge][0])
    assert py.layout.encode("build", "arch", "near") in py.legal_actions()
    step("build", "post", "capital:0")
    assert py.layout.encode("build", "arch", "near") not in py.legal_actions()
    step("stop")
    step("procedure", "install", "middle")
    for group in columns:
        for metric, expected in (
            ("all_used_cards", 1),
            ("automated_cards", int(group == "middle")),
        ):
            key = group + metric
            selector = next(q for q in rules.selectors if q.id == key)
            assert (
                lua.metric(lua, key) == py.procedure.count(py, 0, selector) == expected
            )
