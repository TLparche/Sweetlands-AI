import pytest
from test_engine_solo_rules import act, count, effect, game, keys, synthetic

from sweetlands.engine import CHANCE
from sweetlands.engine.solo import SoloProcedure, SoloSpec
from sweetlands.ruleset.models import Ability, Card, Rule, Selector


def card(key, icons=(), color="violet", cost=(), abilities=()):
    return Card.model_validate(
        {
            "id": key,
            "CardID": key,
            "color": color,
            "icons": list(icons),
            "cost": list(cost),
            "abilities": list(abilities),
        }
    )


def ability(trigger, effect):
    return {"trigger": trigger, "effect": effect}


def add_ore(n):
    return {"op": "gain", "res": {"ore": n}}


def deal(g, key):
    i = g.spec.index["cards"][key]
    g.state.draw_pile[i] -= 1
    g.state.hand[0, i] += 1


def test_price_play_order_install_and_pass():
    r = synthetic()
    r.meta.icon_tags = {"spot": ["spot"]}
    r.selectors.extend(
        [
            Selector(id="tags", metric="owned_icons", icon="spot"),
            Selector(id="stock", metric="holding", resource="ore"),
        ]
    )
    r.characters[0].icons = ["spot"]
    r.cards = [
        card(
            "a",
            ["spot", "spot"],
            cost=[{"op": "pay", "res": {"ore": {"sub": [8, {"count": "tags"}]}}}],
            abilities=[
                ability("immediate", add_ore({"count": "stock"})),
                ability("immediate", add_ore({"count": "tags"})),
                ability("on:industry_bonus", add_ore({"count": "stock"})),
            ],
        ),
        card("b", abilities=[ability("on:industry_bonus", add_ore(5))]),
        card("c", abilities=[ability("pass", add_ore(3))]),
    ]
    r.personal_boards[0].abilities = [
        Ability.model_validate(ability("on:industry_left", add_ore(1)))
    ]
    r.passing.insert(
        0,
        Rule.model_validate(
            {
                "id": "aaa",
                "trigger": "pass",
                "effect": {"op": "collect", "trigger": "pass", "section": "cards"},
            }
        ),
    )
    g = game(SoloSpec(r))
    for key in "abc":
        deal(g, key)
    assert count(g, "tags") == 1
    act(g, "card", "a")
    assert count(g, "stock") == 10 and count(g, "tags") == 3
    assert keys(g) == {("procedure", "ability", "0"), ("procedure", "ability", "1")}
    act(g, "procedure", "ability", "1")
    assert count(g, "stock") == 26
    act(g, "procedure", "install", "left")
    act(g, "card", "b")
    act(g, "procedure", "install", "left")
    act(g, "card", "c")
    assert g.state.stack[-1].kind == "TURN"
    effect(g, op="industry", group="left")
    assert count(g, "stock") == 59
    act(g, "pass")
    assert count(g, "stock") == 62


def test_exchange_reserves_all_costs_and_can_stop():
    g = game(SoloSpec(synthetic()))
    s = g.state
    s.income[0, 0] = 1
    before = s.resources.copy()
    exchange = {
        "op": "optional_repeat",
        "max": 4,
        "cost": [
            {"op": "pay", "res": {"ore": 2}},
            {"op": "pay_income", "res": {"ore": 2}},
        ],
        "effect": {"op": "diamond", "q": 3},
    }
    effect(g, **exchange)
    assert s.stack[-1].kind == "TURN" and (s.resources == before).all()
    s.income[0, 0] = 5
    effect(g, **exchange)
    assert keys(g) == {("procedure", "accept"), ("procedure", "decline")}
    act(g, "procedure", "accept")
    act(g, "procedure", "decline")
    assert (
        (s.resources == before - 2).all() and s.income[0, 0] == 3 and s.diamonds[0] == 5
    )
    effect(g, **{**exchange, "max": 1})
    act(g, "procedure", "accept")
    assert s.stack[-1].kind == "TURN" and s.income[0, 0] == 1


def test_discount_floor_and_exchange_hand_floor():
    r = synthetic()
    r.rounds.hand_floor = [1] * r.rounds.count
    r.cards = [
        card("a", cost=[{"op": "pay", "res": {"ore": {"sub": [2, 7]}}}]),
        card("b"),
        card("c"),
    ]
    g = game(SoloSpec(r))
    s = g.state
    s.resources.fill(0)
    for k in "ab":
        deal(g, k)
    act(g, "card", "a")
    act(g, "procedure", "decline")
    assert s.resources.sum() == 0 and s.hand.sum() == 1
    exchange = {
        "op": "optional_repeat",
        "max": 1,
        "cost": [{"op": "diamond", "q": -1}, {"op": "discard", "n": 1}],
        "effect": add_ore(1),
    }
    effect(g, **exchange)
    assert s.stack[-1].kind == "TURN" and s.diamonds[0] == 2
    deal(g, "c")
    effect(g, **exchange)
    act(g, "procedure", "accept")
    assert s.resources.sum() == 0
    act(g, "discard", "b")
    assert s.resources.sum() == 1 and s.hand.sum() == 1 and s.diamonds[0] == 1


def test_build_on_terrain_and_filtered_counts():
    r = synthetic()
    r.selectors.extend(
        [
            Selector(id="built", metric="placed_buildings", terrain="plain"),
            Selector(id="flipped", metric="flipped_terrain", terrain="plain"),
        ]
    )
    g = game(SoloSpec(r))
    s = g.state
    near, far = (g.spec.hexes[k] for k in ("near", "far"))
    s.terrain[0, [near, far]] = 0
    s.flipped[near] = s.eligible[near] = True
    s.face[near] = 0
    effect(g, op="build_on", terrain="plain", kinds=["post"], max=1, min=1)
    assert keys(g) == {("build", "post", "near")}
    act(g, "build", "post", "near")
    assert count(g, "built") == count(g, "flipped") == 1


def search_game(mode):
    r = synthetic()
    r.meta.icon_tags = {"spot": ["spot"]}
    r.cards = [
        card("a", ["spot"]),
        card("b", ["spot"]),
        card("c"),
        card("d", ["spot"], "other"),
    ]
    return game(SoloSpec(r), SoloProcedure(card_search=mode))


def force(g, card_id):
    assert g.current_actor == CHANCE
    action = g.layout.encode("chance_card", card_id)
    assert action in dict(g.chance_outcomes())
    g.apply_chance(action)


@pytest.mark.parametrize("mode", ["choose", "reveal"])
def test_filtered_search_and_shuffle_replay(mode):
    g = search_game(mode)
    peer = search_game("reveal" if mode == "choose" else "choose")
    assert g.state_hash() != peer.state_hash()
    effect(g, op="search_cards", n=3, color="violet", icon="spot")
    if mode == "choose":
        g.state.deck_top[0] = g.spec.index["cards"]["b"]
        assert keys(g) == {("procedure", "search", "a"), ("procedure", "search", "b")}
        act(g, "procedure", "search", "b")
        assert g.state.deck_top[0] == -1
        act(g, "procedure", "search", "a")
    else:
        assert set(dict(g.chance_outcomes()).values()) == {0.25}
        force(g, "c")
        assert g.layout.encode("chance_card", "c") not in dict(g.chance_outcomes())
        for key in "bad":
            force(g, key)
    assert g.state.hand[0].tolist() == [1, 1, 0, 0]
    assert g.state.draw_pile.tolist() == [0, 0, 1, 1]
    assert g.state.discard_pile.sum() == 0
    assert set(dict(g.chance_outcomes()).values()) == {0.5}
    replica = g.clone()
    action = g.sample_chance()
    replica.apply_chance(action)
    assert replica.state_hash() == g.state_hash()
    effect(g, op="draw", n=1)
    assert g.chance_outcomes() == [(action, 1.0)]
    g.apply_chance(action)
    assert g.state.hand.sum() == 3 and g.state.draw_pile.sum() == 1


def test_search_stops_at_first_match_and_handles_empty_deck():
    g = search_game("reveal")
    effect(g, op="search_cards", n=1, icon="spot")
    force(g, "a")
    assert g.state.stack[-1].params == ("shuffle",)
    force(g, "c")
    effect(g, op="search_cards", n=1, icon="spot")
    assert keys(g) == {("chance_card", "c")}
    force(g, "c")
    force(g, "b")
    force(g, "d")
    effect(g, op="draw", n=2)
    force(g, "d")
    force(g, "c")
    effect(g, op="search_cards", n=1, icon="spot")
    assert g.chance_outcomes() == [(g.layout.encode("procedure", "shuffle_empty"), 1.0)]
    g.sample_chance()
    assert g.state.stack[-1].kind == "TURN"


def test_wild_play_counts_all_colors_and_installation_counts_one_column():
    r = synthetic()
    columns = r.rounds.solo.columns
    columns["middle"] = "blue"
    g = game(SoloSpec(r))
    deal(g, "note")
    act(g, "card", "note")

    def counts(game, metric):
        return [
            game.procedure.count(
                game, 0, Selector(id="sample", metric=metric, color=color)
            )
            for color in columns.values()
        ]

    assert counts(g, "all_used_cards") == [1, 1, 1]
    for group in columns:
        branch = g.clone()
        act(branch, "procedure", "install", group)
        assert counts(branch, "all_used_cards") == [1, 1, 1]
        assert counts(branch, "automated_cards") == [int(k == group) for k in columns]
        assert branch.state.tableau.sum() == 1
