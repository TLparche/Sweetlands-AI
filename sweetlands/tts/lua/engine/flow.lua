local U = sl_require("engine.common")
local M = {}
local waiting = {TURN = true, CHOICE = true, PAY_CHOICE = true, DRAW_PICK = true,
    CARD_CHANCE = true, BLOCK_CHANCE = true, PROCEDURE_CHANCE = true, PROCEDURE_CHOICE = true}
local targets = {DISCARD = true, PLACE_TERRAIN = true, PLACE_ROAD = true,
    BUILD = true, TRACK = true, TARGET = true}

function M.pump(g)
    local s = g.s
    while #s.stack > 0 do
        local f = s.stack[#s.stack]
        local k, p = f.kind, f.params
        if waiting[k] then return end
        if targets[k] then
            if f.minimum == 0 then return end
            local options = g:targets(f)
            if k == "PLACE_TERRAIN" or k == "PLACE_ROAD" then
                local sites, count = {}, 0
                for _, key in ipairs(options) do
                    local h = g.d.decode[key][2]
                    if not sites[h] then sites[h], count = true, count + 1 end
                    if count >= f.minimum then return end
                end
                error("unavailable: placement sites", 0)
            end
            if #options > 0 then return end
            if g:paying() then error("unavailable: required payment", 0) end
        end
        table.remove(s.stack)
        if k == "EFFECT" then g:execute(p[1])
        elseif k == "REPEAT" then
            if f.remaining > 1 then g:push(U.frame(k, p, f.remaining - 1)) end
            g:effects(p)
        elseif k == "TRIGGER" then g:trigger(p[1], p[2])
        elseif k == "ABILITY" then
            local ability = p[1]
            if g:active(ability) then
                for _, parent in ipairs(s.stack) do
                    if parent.kind == "END_ABILITY" and parent.params[1] == ability then error("unresolved effect recursive ability", 0) end
                end
                g:push(U.frame("END_ABILITY", {ability}))
                g:effects({ability.effect})
            end
        elseif k == "PROCEDURE" then g:advance(type(p[1]) == "string" and p or p[1])
        elseif k == "DRAW" and f.remaining > 0 then
            if U.sum(s.draw_pile) == 0 then
                s.draw_pile = U.list(s.discard_pile)
                U.fill(s.discard_pile, 0)
            end
            if U.sum(s.draw_pile) > 0 then
                f.kind = #p > 0 and "DRAW_PICK" or "CARD_CHANCE"
                g:push(f)
            elseif g:paying() and f.minimum > 0 then error("unavailable: empty draw pile", 0) end
        elseif k == "REVEAL" then
            f.kind = "BLOCK_CHANCE"
            if #g:weights(f) > 0 then g:push(f) end
        elseif k == "OCCUPY" then s.occupancy[p[1] + 1] = 0
        elseif not targets[k] and k ~= "DRAW" and k ~= "END_ABILITY" and k ~= "PAID" then error("unknown frame " .. k) end
    end
end

function M.continuation(g)
    local f = g.s.stack[#g.s.stack]
    if not f or (f.kind ~= "CHOICE" and not g:paying()) then return true end
    local chance = g:actor() == "chance"
    for _, key in ipairs(g:options(f)) do
        if g:available(f, key) ~= chance then return not chance end
    end
    return chance
end

function M.feasible(g, key)
    local ok, possible = pcall(function()
        if key then g:take(key) end
        g:pump()
        return g:continuation()
    end)
    if ok then return possible end
    if string.sub(possible, 1, 12) == "unavailable:" then return false end
    if key and string.sub(possible, 1, 17) == "unresolved effect" then return true end
    error(possible, 0)
end

local immediate = {gain = true, gain_income = true, points = true, draw = true,
    modifier = true, take_disc = true}
local direct = {TURN = true, BUILD = true, TARGET = true, TRACK = true,
    PLACE_TERRAIN = true, PLACE_ROAD = true, PROCEDURE_CHOICE = true}

function M.available(g, f, key)
    local paying, k = g:paying(), f.kind
    local parent = g.s.stack[#g.s.stack - 1]
    if k == "DISCARD" and (not paying or (parent and parent.kind == "PAID")) then return true end
    if (k == "CHOICE" or k == "PAY_CHOICE") and f.remaining == 1 then
        local selected = tonumber(g.d.decode[key][2])
        for _, pair in ipairs(f.params) do
            if pair[1] == selected then
                local e = pair[2]
                if not paying and immediate[e.op] then return true end
                if e.op == "pay" and parent and parent.kind == "PAID" then return g:can_pay({e}) end
            end
        end
    end
    if not paying and (direct[k] or g:actor() == "chance") then return true end
    return g:fork():feasible(key)
end

function M.legal_keys(g)
    if g.keys then return g.keys end
    local keys, seen = U.list(), {}
    local f = g.s.stack[#g.s.stack]
    if f then
        for _, key in ipairs(g:options(f)) do
            if not seen[key] and g:available(f, key) then
                keys[#keys + 1], seen[key] = key, true
            end
        end
    end
    table.sort(keys)
    g.keys, g.allowed = keys, seen
    return keys
end

return M
