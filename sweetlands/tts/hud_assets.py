from .save import iter_objects


def bind_hud(profile, save, data, hooks):
    selectors = profile.get("icons", {})
    needed = {entry["guid"] for entry in selectors.values()}
    objects = {o["GUID"]: o for _, o in iter_objects(save) if o.get("GUID") in needed}
    assets = []
    data["hud_icons"] = {}
    for key, entry in sorted(selectors.items()):
        value = objects[entry["guid"]]
        for field in entry["path"]:
            value = value[field]
        if not isinstance(value, str) or not value:
            raise ValueError(f"missing HUD image for {key}")
        name = "sl_icon_" + key
        assets.append({"Name": name, "URL": value, "Type": 0})
        data["hud_icons"][key] = name
    discard = profile.get("discard")
    if discard:
        events = {
            e
            for hook in hooks
            for e in hook["wrap"].values()
            if data["capture"] in hook.get("capture", [])
        }
        if not set(discard["events"]) <= events:
            raise ValueError("missing discard hook bindings")
        data["discard"] = {k: v for k, v in discard.items() if k != "hooks"}
    return assets
