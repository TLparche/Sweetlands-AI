local json = sl_require("core.json")
local M = {null = json.null}

function M.list(values)
    local out = json.array()
    for i, v in ipairs(values or {}) do out[i] = v end
    return out
end

function M.extend(out, values)
    for _, v in ipairs(values or {}) do out[#out + 1] = v end
    return out
end

function M.contains(values, key)
    for _, v in ipairs(values or {}) do if v == key then return true end end
    return false
end

function M.count(values, item)
    local n = 0
    for _, v in ipairs(values) do if v == item then n = n + 1 end end
    return n
end

function M.sum(values)
    local total = 0
    for _, v in ipairs(values) do total = total + v end
    return total
end

function M.fill(values, value)
    for i = 1, #values do values[i] = value end
end

function M.frame(kind, params, remaining, minimum, free_used)
    return {kind = kind, params = M.list(params), remaining = remaining or 1,
        minimum = minimum or 0, free_used = free_used or 0}
end

function M.stage(name, ...)
    return M.frame("PROCEDURE", {{name, ...}})
end

function M.decision(name, ...)
    return M.frame("PROCEDURE_CHOICE", {name, ...})
end

function M.enumerate(values)
    local entries = {}
    for i, v in ipairs(values) do entries[i] = {i - 1, v} end
    return entries
end

function M.copy(value, mode, refs)
    if type(value) ~= "table" or value == json.null then return value end
    if refs and value._ref and refs[value._ref] == value then
        if mode == "digest" or mode == "snapshot" then return {ref = value._ref} end
        return value
    end
    if mode == "thaw" then
        if value._literal then value = value._literal
        elseif value.ref then return assert(refs[value.ref]) end
    end
    local copy = setmetatable({}, getmetatable(value))
    for k, v in pairs(value) do copy[k] = M.copy(v, mode, refs) end
    if mode == "snapshot" and (value.ref ~= nil or value._literal ~= nil) then
        return {_literal = copy}
    end
    return copy
end

function M.random(g)
    g.rng = (g.rng * 16807) % 2147483647
    return (g.rng - 1) / 2147483646
end

local cache = setmetatable({}, {__mode = "k"})

function M.compile(data)
    if cache[data] then return cache[data] end
    assert(data.version == 1, "unknown engine data version")
    local r = data.rules
    local d = {data = data, rules = r, cfg = r.rounds.solo, ix = data.index,
        encode = {}, decode = {}, refs = {}, levels = {}, slots = {}, blocks = {},
        cells = {}, edges = {}, rows = {}, row_slots = {}, tiles = {}, passive = {}}
    local function register(node)
        if type(node) ~= "table" then return end
        if node._ref and (type(node.op) == "string" or type(node.trigger) == "string") then
            d.refs[node._ref] = node
        end
        for _, child in pairs(node) do register(child) end
    end
    register(r)
    for _, entry in ipairs(data.actions) do
        local parts = {}
        for i = 2, #entry do parts[i - 1] = entry[i] end
        d.decode[entry[1]] = parts
        local node = d.encode
        for _, part in ipairs(parts) do
            node[part] = node[part] or {}
            node = node[part]
        end
        node[1] = entry[1]
    end
    for i, key in ipairs(data.cells) do d.cells[key] = i end
    for i, key in ipairs(data.edges) do d.edges[key] = i end
    for _, h in ipairs(r.maps[1].sides[1].hexes) do d.tiles[d.cells[h.id]] = h end
    for i, t in ipairs(r.tracks) do
        d.levels[i] = {}
        for _, level in ipairs(t.levels) do d.levels[i][level.position] = level end
    end
    local slot = 0
    for _, space in ipairs(r.spaces) do
        d.slots[space.id] = {}
        for _, v in ipairs(space.slots) do
            slot = slot + 1
            d.slots[space.id][v.id] = {slot, v}
        end
    end
    local block = 0
    for _, deck in ipairs(r.solo_decks) do
        d.blocks[deck.id] = {}
        for _, c in ipairs(deck.cards) do
            block = block + 1
            d.blocks[deck.id][c.id] = {block, c}
        end
    end
    for i, b in ipairs(r.personal_boards) do
        d.rows[i] = {}
        for _, row in ipairs(b.rows) do d.rows[i][row.building] = row end
    end
    for _, entry in ipairs(data.row_slots) do
        d.row_slots[entry[1]] = d.row_slots[entry[1]] or {}
        d.row_slots[entry[1]][entry[2]] = entry[3] + 1
    end
    for _, section in ipairs({"characters","personal_boards","cards","tech_tiles","support_tiles","buildings"}) do
        for i, item in ipairs(r[section]) do
            for _, a in ipairs(item.abilities) do
                if a.trigger == "ongoing" and item.enabled ~= false then
                    d.passive[#d.passive + 1] = {section, i, a}
                end
            end
        end
    end
    cache[data] = d
    return d
end

return M
