local json = sl_require("core.json")
local util = sl_require("core.util")
local state = {seq = 0}
local sections = {}
local reserved = {schema=true, build_id=true, ruleset_hash=true, seq=true, round=true,
    phase=true, turn_color=true, turn_order=true, sections_present=true, warnings=true}

function state.register(name, fn)
    assert(type(name) == "string" and name ~= "" and not reserved[name], "invalid section name")
    assert(type(fn) == "function", "invalid section function")
    sections[name] = fn
end

local function read_section(name, viewer, warn)
    local value = sections[name](viewer, warn)
    assert(type(value) == "table" and value ~= json.null, "expected section table")
    local snapshot = json.decode(json.encode(value))
    if name == "players" and viewer ~= nil then
        for color, player in pairs(snapshot) do
            if string.lower(color) ~= string.lower(viewer) and player.hand and player.hand ~= json.null then
                player.hand.card_ids = json.null
            end
        end
    end
    return snapshot
end

function SL_dumpState(viewer)
    local round, phase = state.round, state.phase
    local clock_error
    if state.clock then
        local ok, r, p = pcall(state.clock)
        if ok then round, phase = r, p else clock_error = tostring(r) end
    end
    local result = {
        schema = "sl.tts.state/1", build_id = SL_BUILD.build_id or json.null,
        ruleset_hash = SL_BUILD.ruleset_hash or json.null, seq = state.seq,
        round = round or json.null, phase = phase or json.null,
        turn_color = Turns and Turns.turn_color or json.null, turn_order = json.array(),
        sections_present = json.array(), warnings = json.array()
    }
    local order = Turns and (Turns.getTurnOrder and Turns.getTurnOrder() or Turns.order)
    if clock_error then table.insert(result.warnings, "clock: " .. clock_error) end
    for _, color in ipairs(order or {}) do table.insert(result.turn_order, color) end
    for _, name in ipairs(util.keys(sections)) do
        local function warn(reason)
            table.insert(result.warnings, name .. ": " .. reason)
        end
        local ok, section = pcall(read_section, name, viewer, warn)
        if ok then
            result[name] = section
            table.insert(result.sections_present, name)
        else
            warn(type(section) == "string" and section or "section failed")
        end
    end
    return json.encode_ascii(result)
end

SL.state = state
return state
