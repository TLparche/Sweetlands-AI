from .inventory import walk


def _is_deck(obj):
    return "DeckIDs" in obj or obj.get("Name") in {"Deck", "DeckCustom"}


def _cell(card_id, layers, path):
    sheet, cell = divmod(card_id, 100)
    key = str(sheet)
    spec = next(
        (p["CustomDeck"][key] for p in layers if key in (p.get("CustomDeck") or {})),
        None,
    )
    if spec is None:
        raise ValueError(f"missing sheet {key} at {path}")
    width, height = spec["NumWidth"], spec["NumHeight"]
    if min(width, height) < 1 or cell >= width * height or card_id < 0:
        raise ValueError(f"invalid sheet dimensions or card index at {path}")
    row, column = divmod(cell, width)
    return {
        "sheet": key,
        "cell": cell,
        "row": row,
        "column": column,
        "num_width": width,
        "num_height": height,
        "face_url": spec["FaceURL"],
        "back_url": spec.get("BackURL", ""),
        "unique_back": bool(spec.get("UniqueBack")),
    }


def card_index(save):
    cards = []
    decks = []
    by_id = {}
    for path, ancestors, obj in walk(save):
        is_deck = _is_deck(obj)
        if not is_deck and "CardID" not in obj:
            continue
        parent = next((p for p in reversed(ancestors) if _is_deck(p)), {})
        common = {
            "guid": obj.get("GUID"),
            "path": path,
            "deck_guid": parent.get("GUID"),
            "nickname": obj.get("Nickname", ""),
            "description": obj.get("Description", ""),
            "gm_notes": obj.get("GMNotes", ""),
            "tags": obj.get("Tags") or [],
        }
        if is_deck:
            ids = obj.get("DeckIDs") or []
            decks.append(
                {
                    **common,
                    "sheet_keys": sorted(obj.get("CustomDeck") or {}),
                    "card_ids": ids,
                }
            )
        else:
            ids = [obj["CardID"]]
            cards.append({**common, "card_id": obj["CardID"]})
        for card_id in ids:
            entry = _cell(card_id, (obj, *reversed(ancestors)), path)
            if by_id.setdefault(str(card_id), entry) != entry:
                raise ValueError(f"conflicting sheet definitions for card {card_id}")
    for deck in decks:
        deck["count"] = len(deck["card_ids"]) or sum(
            card["deck_guid"] == deck["guid"] for card in cards
        )
    return {"by_id": by_id, "cards": cards, "decks": decks}
