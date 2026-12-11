local state = sl_require("shell.state")
local counters = sl_require("shell.counters")
local ledger = sl_require("core.ledger")
local json = sl_require("core.json")
local util = sl_require("core.util")
local groups = {counter = "res", income = "income", points = "points"}
local basic = {}

local function player(rows, color)
    local key = color:sub(1, 1):upper() .. color:sub(2):lower()
    rows[key] = rows[key] or {}
    return rows[key]
end

local function read_role(guids)
    if type(guids) == "table" then
        assert(#guids == 1, "expected one counter")
        guids = guids[1]
    end
    local object = assert(getObjectFromGUID(guids), "missing counter")
    local value = tonumber(object.getGMNotes())
    assert(util.finite(value), "invalid counter value")
    return value
end

local function hand_count(zone)
    local count = 0
    for _, obj in ipairs(zone.getObjects(true)) do
        if obj.type == "Card" then
            count = count + 1
        elseif obj.type == "Deck" then
            count = count + obj.getQuantity()
        end
    end
    return count
end

local function read_hand(guid)
    local zone = assert(getObjectFromGUID(guid), "missing hand zone")
    local color = zone.getValue()
    assert(type(color) == "string" and color ~= "", "missing hand owner")
    return color, hand_count(zone)
end

local function hands(warn)
    local totals = {}
    local complete = true
    for _, guid in ipairs((SL_DATA.roles or {})["zone.hand"] or {}) do
        local ok, color, count = pcall(read_hand, guid)
        if ok then
            totals[color] = (totals[color] or 0) + count
        else
            complete = false
            if warn then warn("zone.hand: " .. tostring(color)) end
        end
    end
    return totals, complete
end

function basic.hand_count(color)
    local totals, complete = hands()
    if complete then return totals[color] end
end

state.register("players", function(viewer, warn)
    local roles = SL_DATA.roles or {}
    local rows = {}
    for _, seated in ipairs(Player.getPlayers()) do player(rows, seated.color) end

    local function add_counter(color, group, id, ok, value)
        local row = player(rows, color)
        if ok then
            if group == "res" and id == SL_DATA.diamond then
                row.diamonds = value
            else
                row[group] = row[group] or {}
                row[group][id] = value
            end
        else
            warn(color .. "." .. group .. "." .. id .. ": " .. tostring(value))
        end
    end

    for color, mapping in pairs(roles.counters or {}) do
        for id in pairs(mapping) do
            local group, name = id:match("^(%w+)%.(.+)$")
            add_counter(color, group or "res", name or id, pcall(counters.read, color, id))
        end
    end
    for _, key in ipairs(util.keys(roles)) do
        local kind, color, id = key:match("^([^.]+)%.([^.]+)%.([^.]+)$")
        local group = groups[kind]
        if group then
            local row = player(rows, color)
            local field = row[group]
            if (not field or field[id] == nil) and not (group == "res" and id == SL_DATA.diamond and row.diamonds ~= nil) then
                add_counter(color, group, id, pcall(read_role, roles[key]))
            end
        end
    end
    for color, count in pairs(hands(warn)) do
        player(rows, color).hand = {count = count, card_ids = json.null}
    end
    if basic.read_cards then basic.read_cards(rows, viewer, warn) end
    return rows
end)

state.register("ledger_tail", function() return ledger.tail() end)

return basic
