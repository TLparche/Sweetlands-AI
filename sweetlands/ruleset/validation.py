import json
from collections import Counter, defaultdict

from sweetlands.paths import PrivateDataMissing, private_dir

from .dsl import (
    AllocateSteps,
    CopySpace,
    EffectNode,
    Industry,
    Manual,
    Model,
    Round,
    SearchCards,
)
from .models import (
    Block,
    Card,
    Character,
    FinalTile,
    Item,
    MapSide,
    MilestoneFace,
    Review,
    Selector,
    Space,
    Track,
)
from .storage import expected_counts, load_ruleset, ruleset_hash


def _duplicates(values):
    return [key for key, count in Counter(values).items() if count > 1]


def _check_multiplayer(rules, errors):
    faces = {row.id: row for row in rules.milestones if isinstance(row, MilestoneFace)}
    finals = [row for row in rules.final_tiles if isinstance(row, FinalTile)]
    setups = rules.setup_by_players or []
    boards = rules.imitation_boards or []
    policies = rules.multiplayer or []
    supported = set(range(1, 5))
    if _duplicates(rules.meta.players):
        errors.append("meta.players: duplicate player count")
    if not (
        faces
        or finals
        or setups
        or boards
        or policies
        or set(rules.meta.players) == supported
    ):
        return
    if {row.players for row in setups} != supported or len(setups) != len(supported):
        errors.append("setup_by_players: expected one row per player count")
    if len(faces) != 12 or len(rules.milestones) != len(faces):
        errors.append("milestones: expected twelve distinct faces")
    for key, face in faces.items():
        other = faces.get(face.opposite)
        if not other or other.id == key or other.opposite != key:
            errors.append(f"milestones.{key}: opposite face must point back")
    if len(finals) != 4 or len(finals) != len(rules.final_tiles):
        errors.append("final_tiles: expected four ranking tiles")
    if len(boards) != 2:
        errors.append("imitation_boards: expected two boards")
    if _duplicates(space for board in boards for space in board.spaces):
        errors.append("imitation_boards: repeated board space")
    kinds = {p.kind for p in policies}
    required = {
        "turn_order",
        "personal_setup",
        "support_placement",
        "track_race",
        "milestone_claims",
        "final_ranking",
    }
    if kinds != required or len(kinds) != len(policies):
        errors.append("multiplayer: expected one policy of each kind")
    pool = Counter(t.category for t in rules.support_tiles if t.enabled)
    for row in setups:
        path = f"setup_by_players.{row.id}"
        drawn = Counter(k for space in row.support for k in space)
        if (
            not all(row.support)
            or drawn != Counter(row.support_draws)
            or row.support_draws.keys() - pool.keys()
            or drawn - pool
        ):
            errors.append(f"{path}: support layout and supply disagree")
        if len(row.support) <= row.players:
            errors.append(f"{path}: no free support destination")
        if _duplicates(row.boards):
            errors.append(f"{path}: repeated board")
        if row.milestone_draws > len(faces) // 2 or row.final_draws > len(finals):
            errors.append(f"{path}: draw exceeds tile supply")
        if row.solo_decks and not rules.solo_decks:
            errors.append(f"{path}: solo deck unavailable")


def _check_inventory(ruleset, path, errors):
    with path.open(encoding="utf-8-sig") as stream:
        index = json.load(stream)
    if not isinstance(index, dict):
        errors.append("cards.json: expected a CardID index")
        return {}
    tags_by_id = defaultdict(list)
    if isinstance(index.get("cards"), list):
        for row in index["cards"]:
            if not isinstance(row, dict) or "card_id" not in row:
                errors.append("cards.json: invalid inventory card record")
                return {}
            tags_by_id[str(row["card_id"])].append(row.get("tags"))
    else:
        for card_id, row in index.items():
            if isinstance(row, dict):
                tags_by_id[card_id].append(row.get("Tags"))
    corrections = ruleset.meta.icon_corrections or {}
    applied = set()
    colors, icons = ruleset.meta.color_tags, ruleset.meta.icon_tags
    for card in ruleset.cards:
        records = tags_by_id.get(card.card_id, [])
        if not records or any(
            not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags)
            for tags in records
        ):
            errors.append(f"cards.{card.id}: inventory CardID or Tags missing")
            continue
        printed = Counter(card.icons)
        correction = corrections.get(card.card_id)
        for tags in records:
            if [colors[tag] for tag in tags if tag in colors] != [card.color]:
                errors.append(f"cards.{card.id}: inventory color mismatch")
            expected = Counter(icon for tag in tags for icon in icons.get(tag, []))
            if correction and (
                expected == Counter(correction.inventory)
                and expected != printed
                and printed == Counter(correction.printed)
            ):
                applied.add(card.card_id)
            elif correction or printed != expected:
                errors.append(f"cards.{card.id}: inventory icons mismatch")
    for key in sorted(corrections.keys() - applied):
        errors.append(f"meta.icon_corrections.{key}: correction did not match")
    return {key: corrections[key].model_dump() for key in sorted(applied)}


def validate(directory, *, allow_draft=False):
    ruleset = load_ruleset(directory)
    counts, ids = {}, {}
    for section in type(ruleset).model_fields:
        value = getattr(ruleset, section)
        items = [value] if isinstance(value, Item) else value or []
        counts[section] = len(items)
        ids[section] = {item.id for item in items}
    errors, warnings = [], []
    _check_multiplayer(ruleset, errors)
    reviews = Counter()
    effects = Counter()
    slots = {space.id: {slot.id for slot in space.slots} for space in ruleset.spaces}
    board_spaces = {s for board in ruleset.imitation_boards or [] for s in board.spaces}
    colors = set(ruleset.meta.color_tags.values())
    icons = {icon for values in ruleset.meta.icon_tags.values() for icon in values}
    solo = ruleset.rounds.solo
    openings = Counter(s.opens_round or 1 for s in ruleset.spaces)
    reveals = ruleset.rounds.reveals
    for number in sorted((openings.keys() - {1}) | reveals.keys()):
        if openings[number] != reveals.get(number, 0):
            errors.append(f"rounds.reveals.{number}: count disagrees with opens_round")
    if solo:
        if set(solo.columns.values()) - colors or solo.wild not in colors:
            errors.append("rounds.solo.columns: unknown card color")
        if any(price.icon not in icons for price in solo.prices.values()):
            errors.append("rounds.solo.prices: unknown discount icon")
        layout = Counter(k for row in solo.support for k in row)
        pool = Counter(t.category for t in ruleset.support_tiles if t.enabled)
        if layout != Counter(ruleset.rounds.support_draws) or layout - pool:
            errors.append("rounds.solo.support: tile supply and layout disagree")
        if len(solo.support) < 3:
            errors.append("rounds.solo.support: no open destination after blocking")
        if {x.terrain for x in solo.faces} != ids["terrain_types"]:
            errors.append("rounds.solo.faces: missing terrain face")

    def visit(value, path):
        if isinstance(value, (list, tuple)):
            for key in _duplicates(item.id for item in value if isinstance(item, Item)):
                errors.append(f"{path}: duplicate id {key!r}")
            for i, item in enumerate(value):
                visit(item, f"{path}[{i}]")
        elif isinstance(value, dict):
            for key, item in value.items():
                visit(item, f"{path}.{key}")
        elif isinstance(value, Model):
            if isinstance(value, Review):
                reviews[value.status] += 1
            if isinstance(value, EffectNode):
                effects["all"] += 1
                effects["manual"] += isinstance(value, Manual)
            if isinstance(value, CopySpace) and (
                _duplicates(value.targets) or board_spaces.intersection(value.targets)
            ):
                errors.append(f"{path}: invalid copy targets")
            if isinstance(value, Block) and value.slot not in slots.get(
                value.space, set()
            ):
                errors.append(f"{path}: unknown slot in {value.space}")
            if (
                isinstance(value, Space)
                and (value.opens_round or 1) > ruleset.rounds.count
            ):
                errors.append(f"{path}: opening is outside the schedule")
            if isinstance(value, Round) and value.number > ruleset.rounds.count:
                errors.append(f"{path}: round is outside the schedule")
            if isinstance(value, Track) and _duplicates(
                level.position for level in value.levels
            ):
                errors.append(f"{path}: duplicate track position")
            if isinstance(value, MapSide) and _duplicates(
                (h.x, h.y) for h in value.hexes
            ):
                errors.append(f"{path}: duplicate hex coordinates")
            if isinstance(value, MapSide):
                keys = {h.id for h in value.hexes}
                if any(not group or set(group) - keys for group in value.ports or []):
                    errors.append(f"{path}: invalid port cells")
                coords = [(h.x, h.y) for h in value.hexes]
                if _duplicates(
                    coords + list(value.capitals or []) + list(value.draw_zones or [])
                ):
                    errors.append(f"{path}: overlapping printed areas")
            if (
                isinstance(value, (Selector, SearchCards))
                and value.color
                and value.color not in colors
            ):
                errors.append(f"{path}: unknown selector color")
            if (
                isinstance(value, (Selector, SearchCards))
                and value.icon
                and value.icon not in icons
            ):
                errors.append(f"{path}: unknown selector icon")
            if (
                isinstance(value, Selector)
                and value.metric == "owned_icons"
                and not value.icon
            ):
                errors.append(f"{path}: owned icon count requires an icon")
            if (
                isinstance(value, Industry)
                and not value.group
                and path.startswith(
                    ("$.maps[", "$.tracks[", "$.personal_boards[", "$.rounds.")
                )
            ):
                errors.append(f"{path}: industry effect requires a group")
            if (
                isinstance(value, Industry)
                and solo
                and value.group
                and value.group not in solo.columns
            ):
                errors.append(f"{path}: unknown industry column")
            if (
                isinstance(value, AllocateSteps)
                and not value.unresolved
                and isinstance(value.group, str)
                and not any(
                    t.id in value.tracks and t.group == value.group
                    for t in ruleset.tracks
                )
            ):
                errors.append(f"{path}: unknown allocation group")
            if (
                isinstance(value, Track)
                and value.bands is not None
                and (
                    sorted(set(value.bands)) != value.bands
                    or set(value.bands) - {lv.position for lv in value.levels}
                )
            ):
                errors.append(f"{path}: invalid scoring bands")
            if isinstance(value, Card) and (
                value.color not in colors or set(value.icons) - icons
            ):
                errors.append(f"{path}: unknown card color or icon")
            if isinstance(value, Character) and set(value.icons) - icons:
                errors.append(f"{path}: unknown character icon")
            for name, field in type(value).model_fields.items():
                item = getattr(value, name)
                key = f"{path}.{field.alias or name}"
                section = (field.json_schema_extra or {}).get("x-refs")
                if section and item is not None:
                    keys = item if isinstance(item, (list, dict)) else [item]
                    for ref in keys:
                        if ref not in ids[section]:
                            errors.append(f"{key}: unknown {section} id {ref!r}")
                visit(item, key)

    visit(ruleset, "$")
    for key in _duplicates(card.card_id for card in ruleset.cards):
        errors.append(f"cards: duplicate CardID {key!r}")
    for section, expected in expected_counts(directory).items():
        if counts[section] != expected:
            errors.append(f"{section}: expected {expected}, found {counts[section]}")
    if reviews["draft"] and not allow_draft:
        errors.append("draft items require --allow-draft")
    try:
        inventory = private_dir() / "inventory" / "cards.json"
    except PrivateDataMissing:
        inventory = None
    applied = {}
    if inventory is None or not inventory.is_file():
        warnings.append("card inventory unavailable, skipped tag comparison")
    else:
        applied = _check_inventory(ruleset, inventory, errors)
    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "inventory_icon_corrections": applied,
        "sections": counts,
        "review": dict(reviews),
        "manual": {
            "count": effects["manual"],
            "total_effects": effects["all"],
            "ratio": effects["manual"] / effects["all"] if effects["all"] else 0,
        },
        "ruleset_hash": ruleset_hash(ruleset),
    }
