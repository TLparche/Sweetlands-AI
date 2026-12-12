local U = sl_require("engine.common")
local F = U.frame
local M = {}

function M.queue_abilities(g, abilities, trigger)
    for i = #abilities, 1, -1 do
        local a = abilities[i]
        if a.trigger == trigger then g:push(F("ABILITY", {a})) end
    end
end

function M.card_abilities(g, i, trigger)
    local card = g.d.rules.cards[i]
    local abilities = {}
    for _, a in ipairs(card.abilities) do if a.trigger == trigger then abilities[#abilities + 1] = a end end
    if #abilities == 0 then return end
    if g.c.card_effects == "skip" then
        table.insert(g.s.log, {0, "skip." .. trigger, card.id})
    elseif trigger == "immediate" and #abilities > 1 then
        g:push(U.stage("restore_sites", U.list(g.s.eligible)))
        g:push(U.decision("ability_order", U.enumerate(abilities)))
    else g:queue_abilities(abilities, trigger) end
end

function M.trigger(g, trigger, section)
    local s, r, frames = g.s, g.d.rules, {}
    local function collect(list, check_enabled)
        for _, a in ipairs(list) do
            if a.trigger == trigger and (not check_enabled or a.enabled) then frames[#frames + 1] = F("ABILITY", {a}) end
        end
    end
    if not section then
        for _, list in ipairs({r.income, r.passing, r.scoring}) do collect(list, true) end
        if #frames > 0 and (trigger == "income" or trigger == "pass" or trigger == "endgame") then g:schedule(frames) return end
    end
    for _, k in ipairs(section and {section} or {"characters","personal_boards","cards","tech_tiles","support_tiles","buildings"}) do
        if k == "characters" then collect(r.characters[s.characters[1] + 1].abilities)
        elseif k == "personal_boards" then collect(r.personal_boards[s.boards[1] + 1].abilities)
        elseif k == "buildings" then
            for _, i in ipairs(s.buildings) do if i >= 0 then collect(r.buildings[i + 1].abilities) end end
        elseif k ~= "cards" or g.c.card_effects ~= "skip" then
            for i, n in ipairs(k == "cards" and s.tableau or s[k]) do
                if n > 0 and r[k][i].enabled then for j = 1, n do collect(r[k][i].abilities) end end
            end
        end
    end
    g:schedule(frames)
end

function M.allocate(g, e)
    local group = e.group
    if type(group) == "table" then
        local totals, least, seen = {}, math.huge, {}
        for _, key in ipairs(e.tracks) do
            if not seen[key] then
                seen[key] = true
                local k = g:item("tracks", key).group or U.null
                totals[k] = (totals[k] or 0) + g:position(key)
            end
        end
        for _, v in pairs(totals) do least = math.min(least, v) end
        local tied = {}
        for k, v in pairs(totals) do if v == least then tied[#tied + 1] = k end end
        table.sort(tied)
        if #tied > 1 then
            if e.unresolved then g:execute(e.unresolved)
            elseif g.c.choose_tied_group then g:push(U.decision("allocate", tied, e.tracks, e.steps))
            else
                local keys = {}
                for _, k in ipairs(e.tracks) do if U.contains(tied, g:item("tracks", k).group) then keys[#keys + 1] = k end end
                g:push(F("TRACK", keys, e.steps, e.steps))
            end
            return
        end
        group = tied[1]
    end
    local keys = {}
    for _, k in ipairs(e.tracks) do
        if (g:item("tracks", k).group or U.null) == group and not U.contains(keys, k) then keys[#keys + 1] = k end
    end
    if #keys > 0 then g:push(F("TRACK", keys, e.steps, e.steps))
    elseif e.unresolved then g:execute(e.unresolved) end
end

function M.build_frame(g, e, space)
    g:push(F("BUILD", U.extend({space or U.null, e.terrain or U.null}, e.kinds), e.max, e.min))
end

function M.execute(g, e)
    local s, op = g.s, e.op
    if op == "gain" or op == "pay" or op == "gain_income" or op == "pay_income" then
        local row = (op == "gain_income" or op == "pay_income") and s.income or s.resources
        local pay = op == "pay" or op == "pay_income"
        local changes = {}
        for k, expr in pairs(e.res) do
            local i, n = g:idx("resources", k), g:amount(expr)
            if pay and row[i] < n then error("unavailable: resources", 0) end
            changes[i] = pay and -n or n
        end
        for i, v in pairs(changes) do row[i] = row[i] + v end
        if op == "gain_income" and g.c.income_cap then
            for i, v in ipairs(row) do row[i] = math.min(v, g.c.income_cap) end
        end
    elseif op == "points" then
        local i = g:idx("score_kinds", e.kind)
        s.points[i] = s.points[i] + g:quantity(e.q)
    elseif op == "diamond" then
        local n = s.diamonds[1] + g:quantity(e.q)
        if n < 0 then error("unavailable: diamonds", 0) end
        s.diamonds[1] = n
    elseif op == "convert" then
        local i, j = g:idx("resources", e.from), g:idx("resources", e.to)
        if s.resources[i] < e.rate[1] then error("unavailable: conversion", 0) end
        s.resources[i] = s.resources[i] - e.rate[1]
        s.resources[j] = s.resources[j] + e.rate[2]
    elseif op == "take_disc" or op == "return_disc" then
        if op == "return_disc" and s.discs[1] == 0 then error("unavailable: disc", 0) end
        s.discs[1] = s.discs[1] + (op == "take_disc" and 1 or -1)
    elseif op == "draw" or op == "discard" then
        local n, paying = g:amount(e.n), g:paying()
        if op == "discard" then
            local left = math.max(0, U.sum(s.hand) - g.d.rules.rounds.hand_floor[s.round])
            if paying and not e.up_to and left < n then error("unavailable: hand", 0) end
            n = math.min(n, left)
        end
        if n > 0 then g:push(F(string.upper(op), e.up_to and (op == "draw" or paying) and {"optional"} or {}, n, e.up_to and 0 or n)) end
    elseif op == "rabbit" then
        for i = 1, g:amount(e.n) do g:push(U.stage("rabbit", e.up_to)) end
    elseif op == "place_terrain" or op == "place_road" then g:push(F(string.upper(op), e.types, e.max, e.min))
    elseif op == "build" or op == "build_on" then g:build_frame(e)
    elseif op == "track" then
        local n = g:amount(e.steps)
        if n > 0 then g:push(F("TRACK", {e.track}, n, e.up_to and 0 or n)) end
    elseif op == "allocate_steps" then g:allocate(e)
    elseif op == "collect" then
        if e.section == "cards" and g.c.card_effects == "skip" then
            for i, v in ipairs(s.tableau) do if v > 0 then g:card_abilities(i, e.trigger) end end
        else g:push(F("TRIGGER", {e.trigger, e.section})) end
    elseif op == "reveal_blocks" then
        for i = #e.decks, 1, -1 do g:push(F("REVEAL", {e.decks[i]})) end
    elseif op == "seq" then g:effects(e.effects)
    elseif op == "choice" then g:push(F(g:paying() and "PAY_CHOICE" or "CHOICE", U.enumerate(e.options), e.pick, e.pick))
    elseif op == "if" then
        local branch = e["else"]
        if g:condition(e.cond) then branch = e["then"] end
        if branch then g:effects({branch}) end
    elseif op == "repeat" then
        local n = g:repetitions(e)
        if n > 0 then g:push(F("REPEAT", {e.effect}, n)) end
    elseif op == "modifier" then
        for _, f in ipairs(s.stack) do if f.kind == "END_ABILITY" and f.params[1].trigger == "ongoing" then return end end
        s.modifiers[e.target] = (s.modifiers[e.target] or 0) + g:quantity(e.delta)
    elseif op == "optional_repeat" then g:push(U.stage("offer_repeat", e, g:amount(e.max)))
    elseif op == "search_cards" then g:search_next(e, e.n, U.list())
    elseif op == "mixed_placement" then g:push(U.decision("mixed", e, e.terrain.max, e.road.max))
    elseif op == "move_support" then
        if s.passed[1] and s.round == g.d.rules.rounds.count then return end
        if e.actor == "player" then g:push(U.decision("support"))
        else s.tokens[2], s.pass_icons[1] = s.tokens[3], s.pass_icons[2] end
    elseif op == "take_tech" then
        for i, t in ipairs(g.d.rules.tech_tiles) do
            if t.enabled and s.tech_tiles[i] == 0 then g:push(U.decision("tech")) break end
        end
    elseif op == "industry" then
        local frame = U.stage("open_industry", e.group or U.null)
        for i, f in ipairs(s.stack) do
            if f.kind == "PROCEDURE" and f.params[1][1] == "industry_end" then
                local j = i
                while j > 1 and s.stack[j - 1].kind == "PROCEDURE" and s.stack[j - 1].params[1][1] == "open_industry" do j = j - 1 end
                table.insert(s.stack, j, frame)
                return
            end
        end
        g:push(frame)
    elseif op == "first_then" then
        local n = s.modifiers[e.key] or 0
        s.modifiers[e.key] = n + 1
        g:effects(n > 0 and e.later or e.first)
    elseif op == "activate_marker" then
        local i = g:idx("tracks", e.track)
        s.second[i] = math.max(0, s.second[i])
    elseif op == "install_card" then
        if #g:solo_options({"from_hand"}) > 0 then g:push(U.decision("from_hand")) end
    else error("unresolved effect " .. op, 0) end
end

return M
