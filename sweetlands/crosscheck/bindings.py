from sweetlands.extract.inventory import read_json


def dump_data(root, rules, action_map):
    inventory = root / "inventory" / "cards.json"
    if not inventory.is_file() or rules.rounds.solo is None:
        return {}
    inventory = read_json(inventory)
    ids = {
        str(card.card_id): card.id
        for card in rules.cards
        if str(card.card_id) in inventory["by_id"]
    }
    path = root / "tts" / "dump-bindings.json"
    if not path.is_file():
        path = root / "tts" / "wip-t15" / path.name
    physical = read_json(path) if path.is_file() else {}
    source = root / "tts" / "board-sources.json"
    capitals = read_json(source)["capitals"] if source.is_file() else {}
    return {
        "dump": {
            **physical,
            "capitals": {
                k: f"capital:{rules.maps[0].sides[0].capitals.index(tuple(xy))}"
                for k, xy in capitals.items()
            },
            "modifiers": {
                board.id: {
                    row.building: {
                        slot.id: {
                            e.target: e.delta
                            for e in slot.rewards
                            if e.op == "modifier" and isinstance(e.delta, int)
                        }
                        for slot in row.slots
                    }
                    for row in board.rows
                }
                for board in rules.personal_boards
            },
            "card_ids": ids,
            "card_guids": {
                card["guid"]: ids[str(card["card_id"])]
                for card in inventory["cards"]
                if str(card["card_id"]) in ids
            },
            "actions": {obj["guid"]: obj["bindings"] for obj in action_map["objects"]},
        }
    }
