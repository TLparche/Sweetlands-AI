local U = sl_require("engine.common")
local M = {}

local function probe_payment(g, costs, card)
    local p = g:fork()
    p.s.stack = U.list()
    if card then p.s.hand[card] = p.s.hand[card] - 1 end
    p:bill(costs)
    return p:feasible()
end

function M.can_pay(g, costs, card)
    if not costs or #costs == 0 then return true end
    local s = g.s
    local floor = g.d.rules.rounds.hand_floor[s.round]
    if #costs == 1 then
        local e = costs[1]
        if e.op == "pay" then
            for k, v in pairs(e.res) do
                if card and type(v) ~= "number" then return probe_payment(g, costs, card) end
                if s.resources[g:idx("resources", k)] < g:amount(v) then return false end
            end
            return true
        elseif e.op == "discard" and type(e.n) == "number" then
            return e.up_to or e.n == 0 or U.sum(s.hand) - (card and 1 or 0) - e.n >= floor
        elseif e.op == "convert" then return s.resources[g:idx("resources", e.from)] >= e.rate[1]
        elseif e.op == "choice" and e.pick == 1 then
            for _, opt in ipairs(e.options) do if g:can_pay({opt}, card) then return true end end
            return false
        end
    end
    local amounts, group = {}, {}
    local discard, diamonds, discs, flexible = 0, 0, 0, 0
    for _, e in ipairs(costs) do
        if e.op == "pay" then
            for k, v in pairs(e.res) do
                if type(v) ~= "number" then return probe_payment(g, costs, card) end
                amounts[k] = (amounts[k] or 0) + v
            end
        elseif e.op == "discard" and not e.up_to and type(e.n) == "number" then discard = discard + e.n
        elseif e.op == "diamond" and type(e.q) == "number" and e.q < 0 then diamonds = diamonds - e.q
        elseif e.op == "return_disc" then discs = discs + 1
        elseif e.op == "repeat" and not next(group) and type(e.times) == "number" and e.effect.op == "choice" and e.effect.pick == 1 then
            for _, opt in ipairs(e.effect.options) do
                if opt.op ~= "pay" then return probe_payment(g, costs, card) end
                local k, v = next(opt.res)
                if not k or v ~= 1 or next(opt.res, k) then return probe_payment(g, costs, card) end
                group[k] = true
            end
            flexible = e.times
        else return probe_payment(g, costs, card) end
    end
    if s.diamonds[1] < diamonds or s.discs[1] < discs or
        (discard > 0 and U.sum(s.hand) - (card and 1 or 0) - discard < floor) then return false end
    for k, v in pairs(amounts) do if s.resources[g:idx("resources", k)] < v then return false end end
    local left = 0
    for k in pairs(group) do left = left + s.resources[g:idx("resources", k)] - (amounts[k] or 0) end
    return left >= flexible
end

function M.price(g, i)
    local c, cfg = g.d.rules.cards[i], g.d.cfg
    local e, quote = c.cost[1], cfg.prices[c.id]
    local n
    if #c.cost == 1 and e.op == "pay" and e.res[cfg.money] and next(e.res) == cfg.money and not next(e.res, cfg.money)
        and (not quote or type(e.res[cfg.money]) ~= "number") then
        n = g:amount(e.res[cfg.money])
    elseif quote then n = quote.base - g:owned_icons(quote.icon) * quote.discount end
    if not n then return c.cost end
    return {{op = "pay", res = {[cfg.money] = math.max(0, n + g:modifier("play_card.gold_cost"))}}}
end

function M.space_cost(g, space, slot, disc)
    local costs = {}
    for _, e in ipairs(slot.cost) do
        if not disc or e.op ~= "discard" then costs[#costs + 1] = e end
    end
    U.extend(costs, space.cost)
    if space.build_surcharge and not g.c.surcharge_each then costs[#costs + 1] = {op = "pay", res = space.build_surcharge} end
    return costs
end

function M.space_possible(g, space)
    local s = g.s
    for _, e in ipairs(space.rewards) do
        if e.op == "build" or e.op == "build_on" then
            local site = false
            local terrain = e.terrain and g:idx("terrain_types", e.terrain) - 1
            for h, v in ipairs(s.buildings) do
                if v < 0 and (s.flipped[h] or U.contains(g.d.data.capitals, h - 1))
                    and (not terrain or s.terrain[h] == terrain) then site = true break end
            end
            if not site then return false end
            local costs, payable = g:space_cost(space, {cost = {}}, false), false
            for _, k in ipairs(e.kinds) do
                local row = g:row(k)
                if g:condition(row.requires) then
                    for _, v in ipairs(g:available_slots(row)) do
                        if g:can_pay(U.extend(U.list(costs), g:build_cost(row, v, space.id))) then payable = true break end
                    end
                end
                if payable then break end
            end
            if not payable then return false end
        elseif e.op == "rabbit" and U.count(s.rabbits, true) < #g.d.cfg.rabbits then
            local site = false
            for h = 1, #s.buildings do if g:target_site(h) then site = true break end end
            if not site then return false end
        end
    end
    return true
end

return M
