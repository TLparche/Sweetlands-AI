local util = sl_require("core.util")
local ledger = sl_require("core.ledger")
local log = sl_require("core.log")
local counters = {}

local function resolve(color, id)
    local roles = SL_DATA.roles and SL_DATA.roles.counters
    local guid = roles and roles[color] and roles[color][id]
    assert(type(guid) == "string", "unmapped counter: " .. tostring(id))
    return guid, assert(getObjectFromGUID(guid), "missing counter: " .. guid)
end

local function read_object(obj)
    local n = tonumber(obj.getGMNotes())
    assert(util.finite(n), "invalid counter value")
    return n
end

function counters.read(color, id)
    local _, obj = resolve(color, id)
    return read_object(obj)
end

local function plan(rows)
    local changes = {}
    for _, row in ipairs(rows) do
        for _, id in ipairs(util.keys(row.deltas)) do
            local guid, obj = resolve(row.color, id)
            local change = changes[guid]
            if not change then
                local before = read_object(obj)
                change = {obj = obj, before = before, after = before}
                changes[guid] = change
            end
            local n = change.after + row.deltas[id]
            assert(util.finite(n) and n >= 0, "invalid resulting counter: " .. id)
            change.after = n
        end
    end
    return changes
end

local function apply(rows)
    local changes = plan(rows)
    local keys = util.keys(changes)
    for i, guid in ipairs(keys) do
        local change = changes[guid]
        local ok, err = pcall(change.obj.call, "updateLabel", change.after)
        if not ok then
            for j = i, 1, -1 do
                local old = changes[keys[j]]
                local restored, reason = pcall(old.obj.call, "updateLabel", old.before)
                if not restored then log.error(reason) end
            end
            error(err, 0)
        end
    end
end

function counters.can_apply(color, deltas)
    local ok, reason = pcall(function()
        plan({ledger.prepare({color = color, deltas = deltas})})
    end)
    return ok, reason
end

function counters.apply_deltas(color, deltas, round, kind, note)
    local row = ledger.prepare({color = color, deltas = deltas, round = round, kind = kind, note = note})
    apply({row})
    return ledger.record(row)
end

function counters.undo(n)
    local rows = ledger.inverse(n)
    apply(rows)
    return ledger.undo(n)
end

SL.counters = counters
return counters
