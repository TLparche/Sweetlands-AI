local util = sl_require("core.util")
local json = sl_require("core.json")
local ledger = {}
local limit = 256
local entries = json.array()
local seq = 0

local function whole(n)
    return util.finite(n) and n >= 0 and math.floor(n) == n
end

local function entry(row, number)
    assert(type(row.color) == "string" and type(row.deltas) == "table"
        and row.deltas ~= json.null, "invalid entry")
    local round, kind, note = row.round, row.kind, row.note
    if round == nil then round = 0 end
    if kind == nil then kind = "adjust" end
    if note == nil then note = "" end
    assert(whole(round) and type(kind) == "string" and type(note) == "string",
        "invalid entry metadata")
    local deltas = {}
    for id, n in pairs(row.deltas) do
        assert(type(id) == "string" and util.finite(n), "invalid delta")
        deltas[id] = n
    end
    return {seq = number, round = round, color = row.color, kind = kind, deltas = deltas, note = note}
end

function ledger.prepare(row)
    return entry(row, seq + 1)
end

function ledger.record(row)
    local added = ledger.prepare(row)
    seq = added.seq
    if #entries == limit then table.remove(entries, 1) end
    entries[#entries + 1] = added
    return util.copy(added)
end

function ledger.tail(n)
    if n == nil then n = limit end
    assert(whole(n), "invalid tail length")
    local result = json.array()
    for i = math.max(1, #entries - n + 1), #entries do
        result[#result + 1] = util.copy(entries[i])
    end
    return result
end

function ledger.inverse(n)
    if n == nil then n = 1 end
    assert(whole(n) and n <= #entries, "insufficient undo history")
    local result = json.array()
    for i = #entries, #entries - n + 1, -1 do
        local row = util.copy(entries[i])
        for id, v in pairs(row.deltas) do row.deltas[id] = -v end
        result[#result + 1] = row
    end
    return result
end

function ledger.undo(n)
    local result = ledger.inverse(n)
    for i = 1, #result do table.remove(entries) end
    return result
end

function ledger.serialize()
    return json.encode({entries = entries, seq = seq})
end

function ledger.restore(str)
    local saved = json.decode(str)
    assert(type(saved) == "table" and whole(saved.seq) and type(saved.entries) == "table"
        and saved.entries ~= json.null, "invalid ledger")
    local rows = json.array()
    local last, count = 0, 0
    for k in pairs(saved.entries) do
        assert(whole(k) and k >= 1 and k <= #saved.entries, "invalid history")
        count = count + 1
    end
    assert(count == #saved.entries, "invalid history length")
    for i, row in ipairs(saved.entries) do
        assert(whole(row.seq) and row.seq > last and row.seq <= saved.seq, "invalid sequence")
        local restored = entry(row, row.seq)
        if i > count - limit then rows[#rows + 1] = restored end
        last = row.seq
    end
    entries, seq = rows, saved.seq
end

SL.ledger = ledger
return ledger
