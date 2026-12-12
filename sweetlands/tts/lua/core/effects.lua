local util = sl_require("core.util")
local effects = {}
local counts = {place_terrain="max", place_road="max", build="max", rabbit="n", track="steps"}

local function quantity(q, ctx)
    if util.finite(q) then return q end
    if type(q) ~= "table" then return nil end
    if q.count then return (ctx.counts or {})[q.count] end
    if q.level then return (ctx.levels or {})[q.level] end
    local args = q.mul or q.min or q.max or q.floor_div
    if not args then return nil end
    local value = quantity(args[1], ctx)
    for i = 2, #args do
        local next_value = quantity(args[i], ctx)
        if not util.finite(value) or not util.finite(next_value) then return nil end
        if q.mul then value = value * next_value
        elseif q.min then value = math.min(value, next_value)
        elseif q.max then value = math.max(value, next_value)
        else value = math.floor(value / next_value) end
    end
    if util.finite(value) then return value end
end

local function delta(out, id, amount)
    out.deltas[id] = (out.deltas[id] or 0) + amount
end

local function enqueue(out, list, entry)
    entry.order = #out.pending + #out.choices + #out.draw_steps + 1
    table.insert(list, entry)
end

local function visit(e, ctx, out)
    local op = e.op
    if op == "seq" then
        for _, child in ipairs(e.effects) do visit(child, ctx, out) end
        return
    elseif op == "repeat" then
        local n = quantity(e.times, ctx)
        if n then
            for i = 1, n do visit(e.effect, ctx, out) end
            return
        end
    elseif op == "choice" then
        enqueue(out, out.choices, {options=util.copy(e.options), pick=e.pick})
        return
    elseif op == "gain" or op == "pay" or op == "gain_income" then
        local changes = {}
        for id, q in pairs(e.res) do
            local amount = quantity(q, ctx)
            if not amount then table.insert(out.unsupported, op); return end
            local key = op == "gain_income" and "income." .. id or id
            changes[key] = op == "pay" and -amount or amount
        end
        for id, value in pairs(changes) do delta(out, id, value) end
        return
    elseif op == "diamond" or op == "points" then
        local id = ctx.diamond
        if op == "points" then
            local name = (ctx.score_counters or {})[e.kind]
            id = name and "points." .. name
        end
        local amount = quantity(e.q, ctx)
        if id and amount then delta(out, id, amount); return end
    elseif op == "draw" then
        local n = quantity(e.n, ctx)
        if n then
            if e.up_to and n > 0 then
                local options = {}
                for amount = 0, n do table.insert(options, {op="draw", n=amount}) end
                enqueue(out, out.choices, {options=options, pick=1})
            else
                out.draws = out.draws + n
                if n > 0 then enqueue(out, out.draw_steps, {effect={op=op}, remaining=n}) end
            end
            return
        end
    elseif counts[op] or op == "take_disc" then
        local n = op == "take_disc" and 1 or quantity(e[counts[op]], ctx)
        if n then
            if n > 0 then enqueue(out, out.pending, {effect=util.copy(e), remaining=n}) end
            return
        end
    elseif op == "discard" and ctx.original_cost then
        return
    end
    table.insert(out.unsupported, op)
end

function effects.evaluate(effect, context)
    local result = {deltas={}, draws=0, draw_steps={}, pending={}, choices={}, unsupported={}}
    visit(effect, context or {}, result)
    return result
end

return effects
