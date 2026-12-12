from sweetlands.ruleset.dsl import Model
from sweetlands.ruleset.models import Tile


def _selector_refs(value):
    if isinstance(value, Model):
        for name, field in type(value).model_fields.items():
            item = getattr(value, name)
            if (field.json_schema_extra or {}).get("x-refs") == "selectors" and item:
                yield item
            else:
                yield from _selector_refs(item)
    elif isinstance(value, (tuple, list, dict)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _selector_refs(item)


def for_players(rules, players):
    if not rules.setup_by_players:
        return rules
    setup = next((s for s in rules.setup_by_players if s.players == players), None)
    if setup is None or players not in rules.meta.players:
        raise ValueError(f"missing setup for {players} players")
    boards = [b for b in rules.imitation_boards or () if b.id in setup.boards]
    excluded = {
        key
        for b in rules.imitation_boards or ()
        if b.id not in setup.boards
        for key in b.spaces
    }
    schedule = rules.rounds
    if schedule.solo:
        schedule = schedule.model_copy(
            update={"solo": schedule.solo.model_copy(update={"support": setup.support})}
        )
    changes = dict(
        meta=rules.meta.model_copy(update={"players": [players]}),
        spaces=[s for s in rules.spaces if s.id not in excluded],
        rounds=schedule.model_copy(update={"support_draws": setup.support_draws}),
        solo_decks=rules.solo_decks if setup.solo_decks else [],
        imitation_boards=boards or None,
        setup_by_players=[setup],
    )
    if players > 1:
        changes["income"] = [r for r in rules.income if r.effect.op != "reveal_blocks"]
        changes["passing"] = [
            r
            for r in rules.passing
            if not (r.effect.op == "move_support" and r.effect.actor == "opponent")
        ]
        if not setup.milestone_draws:
            changes["milestones"] = []
        if not setup.final_draws:
            changes["final_tiles"] = []
        return rules.model_copy(update=changes)

    removed = (rules.milestones, rules.final_tiles, rules.multiplayer)
    changes.update(
        setup_by_players=None,
        multiplayer=None,
        meta=changes["meta"].model_copy(update={"label": None}),
    )
    for index, section in enumerate(("milestones", "final_tiles"), start=1):
        tiles = getattr(rules, section)
        changes[section] = [t for t in tiles if isinstance(t, Tile) and not t.enabled]
        if tiles and not changes[section]:
            changes[section] = [
                Tile(
                    id=f"mode{index}",
                    category="multiplayer",
                    enabled=False,
                    abilities=[],
                )
            ]
    selected = rules.model_copy(update=changes)
    unused = set(_selector_refs(removed)) - set(_selector_refs(selected))
    return selected.model_copy(
        update={"selectors": [s for s in rules.selectors if s.id not in unused]}
    )
