from sweetlands.tts.state_schema import DumpBindings


def engine_to_dump_view(game):
    s, spec = game.state, game.spec
    color = getattr(game, "color", "Player")
    bindings = getattr(game, "bindings", DumpBindings())
    hidden = getattr(game, "hidden_hand", False)

    def values(section, field):
        return {k: int(field[0, i]) for k, i in spec.index[section].items()}

    def cards(counts):
        return [
            c.id
            for c, n in zip(game.rules.cards, counts, strict=True)
            for _ in range(int(n))
        ]

    points = {
        bindings.points.get(k, k): v for k, v in values("score_kinds", s.points).items()
    }
    char = game.rules.characters[s.characters[0]].id
    player = {
        "character_id": char,
        "res": values("resources", s.resources),
        "income": values("resources", s.income),
        "points": points,
        "diamonds": int(s.diamonds[0]),
        "passed": bool(s.passed[0]),
        "hand": {
            "count": int(s.hand.sum()),
            "card_ids": None if hidden else cards(s.hand[0]),
        },
    }
    industry = spec.index["tracks"][spec.settings.industry]
    pos = {
        "character_id": char,
        "tableau": cards(s.tableau[0]),
        "installed": {
            g: [game.rules.cards[i].id for i in game.installed_in_order(g)]
            for g in spec.groups
        },
        "tech_tiles": [
            {"id": t.id, "flipped": bool(s.flips_used[i])}
            for i, t in enumerate(game.rules.tech_tiles)
            if s.tech_tiles[0, i]
        ],
        "tracks": values("tracks", s.tracks),
        "industry": [int(s.tracks[0, industry]), int(s.second[industry])],
        "passed": bool(s.passed[0]),
        "rows": {
            kind: [
                slot.id
                for slot in row.slots
                if s.row_taken[spec.row_slots[kind, slot.id]]
            ]
            for kind, row in spec.rows[s.boards[0]].items()
        },
        "unlocks": dict(s.modifiers[0]),
    }
    capitals = {v: k for k, v in bindings.capitals.items()}
    rewards = {v: k for k, v in bindings.faces.items()}
    hexes, flipped = [], []
    for key, h in spec.hexes.items():
        key = capitals.get(key, key)
        cell = {"id": key, "capital": h in spec.capitals}
        if s.terrain[0, h] >= 0:
            cell.update(
                terrain=game.rules.terrain_types[s.terrain[0, h]].id,
                flipped=bool(s.flipped[h]),
            )
            if s.face[h] in rewards:
                cell["reward"] = rewards[s.face[h]]
        if s.flipped[h]:
            flipped.append(key)
        if s.buildings[0, h] >= 0:
            cell["building"] = game.rules.buildings[s.buildings[0, h]].id
        if s.rabbits[0, h]:
            cell["rabbit"] = True
        hexes.append(cell)
    board = {
        "map": game.rules.maps[0].id,
        "side": spec.side.id,
        "hexes": hexes,
        "flipped": flipped,
        "roads": [{"id": k} for k, e in spec.edges.items() if s.roads[0, e]],
    }
    spaces, blocked = {}, []
    for (space, slot), i in spec.slot_index.items():
        owner = int(s.occupancy[i])
        spaces.setdefault(space, {})[slot] = "occupied" if owner != -1 else None
        if owner == -2:
            blocked.append({"space": space, "slot": slot})
    tiles = iter(game.rules.support_tiles[i].id for i in s.support_board)
    support = {
        "tiles": [[next(tiles) for _ in group] for group in spec.settings.support],
        "tokens": {color: int(s.tokens[0])},
    }
    opponent = getattr(game, "opponent", None)
    if opponent:
        support["tokens"][opponent] = int(s.tokens[1])
    return {
        "round": s.round,
        "phase": s.phase,
        "players": {color: player},
        "position": {color: pos},
        "board": {color: board},
        "spaces": [{"id": k, "slots": v} for k, v in spaces.items()],
        "solo": {
            "enabled": True,
            "blocked": blocked,
            "cards": list(game.reveals().values())
            if hasattr(game, "reveals")
            else None,
        },
        "support": support,
    }
