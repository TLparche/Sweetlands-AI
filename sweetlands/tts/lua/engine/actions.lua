local U = sl_require("engine.common")
local M = {}

function M.targets(g, f)
    local d, s, k, p, out = g.d, g.s, f.kind, f.params, {}
    local function add(...) out[#out + 1] = g:key(...) end
    if k == "DISCARD" then
        for i, v in ipairs(s.hand) do if v > 0 then add("discard", d.rules.cards[i].id) end end
    elseif k == "PLACE_TERRAIN" then
        for h, v in ipairs(s.terrain) do
            local ground = d.data.ground[h]
            if v < 0 and ground >= 0 then
                local t = d.rules.terrain_types[ground + 1].id
                if U.contains(p, t) and #g:face_options(t) > 0 then
                    for _, j in ipairs(d.data.neighbors[h]) do
                        if U.contains(d.data.capitals, j) or s.terrain[j + 1] >= 0 then add("terrain", d.data.cells[h], t) break end
                    end
                end
            end
        end
    elseif k == "PLACE_ROAD" then
        for i, v in ipairs(s.roads) do
            if not v then
                local allowed = U.contains(d.data.start_edges, i - 1)
                if U.contains(d.data.capital_boundary, i - 1) then
                    allowed = g.c.capital_edges == "all"
                elseif not allowed then
                    for _, j in ipairs(d.data.edge_neighbors[i]) do if s.roads[j + 1] then allowed = true break end end
                end
                if allowed then add("road", d.data.edges[i]) end
            end
        end
    elseif k == "BUILD" then
        local terrain = p[2] ~= U.null and g:idx("terrain_types", p[2]) - 1
        for i = 3, #p do
            if #g:slots_for(p[i], p[1]) > 0 then
                for h, t in ipairs(s.terrain) do
                    if (not terrain or t == terrain) and g:build_site(h) then add("build", p[i], d.data.cells[h]) end
                end
            end
        end
    elseif k == "TRACK" then
        for _, key in ipairs(p) do if #g:markers(key) > 0 then add("track", key) end end
    elseif k == "TARGET" then
        for h = 1, #s.rabbits do if g:target_site(h) then add("target", d.data.cells[h]) end end
    end
    return out
end

function M.reward_possible(g, e)
    if e.op == "choice" then
        local n = 0
        for _, opt in ipairs(e.options) do if g:reward_possible(opt) then n = n + 1 end end
        return n >= e.pick
    end
    return not ((e.op == "place_terrain" or e.op == "place_road") and e.min > 0)
        or #g:targets(U.frame(string.upper(e.op), e.types)) > 0
end

function M.turn_options(g)
    local d, s = g.d, g.s
    local keys = {g:key("pass")}
    for _, space in ipairs(d.rules.spaces) do
        if (space.opens_round or 1) <= s.round then
            for _, slot in ipairs(space.slots) do
                local i = d.slots[space.id][slot.id][1]
                if s.occupancy[i] == -1 then
                    local hand = g:can_pay(g:space_cost(space, slot, false))
                    local disc = s.discs[1] > 0 and d.rules.rounds.personal_disc_waives_hand_cost and g:can_pay(g:space_cost(space, slot, true))
                    if (hand or disc) and g:space_possible(space) then
                        if hand then keys[#keys + 1] = g:key("space", space.id, slot.id) end
                        if disc then keys[#keys + 1] = g:key("procedure", "disc", space.id, slot.id) end
                    end
                    if d.rules.rounds.slot_policy == "first_open" then break end
                end
            end
        end
    end
    if U.sum(s.hand) > d.rules.rounds.hand_floor[s.round] then
        for i, n in ipairs(s.hand) do
            local card = d.rules.cards[i]
            if n > 0 and card.enabled and g:can_pay(g:price(i), i) then keys[#keys + 1] = g:key("card", card.id) end
        end
    end
    for i, n in ipairs(s.tech_tiles) do
        if n > 0 and not s.flips_used[i] then
            local tile = d.rules.tech_tiles[i]
            for _, a in ipairs(tile.abilities) do
                if a.trigger == "on:flip" and g:active(a) then keys[#keys + 1] = g:key("procedure", "flip", tile.id) break end
            end
        end
    end
    return keys
end

function M.actor(g)
    local f = g.s.stack[#g.s.stack]
    if not f then return nil end
    if f.kind == "CARD_CHANCE" or f.kind == "BLOCK_CHANCE" or f.kind == "PROCEDURE_CHANCE" then return "chance" end
    return 0
end

function M.options(g, f)
    local k, out = f.kind, {}
    if g:actor() == "chance" then
        for _, pair in ipairs(g:weights(f)) do out[#out + 1] = pair[1] end
    elseif k == "PROCEDURE_CHOICE" then return g:solo_options(f.params)
    elseif k == "TURN" then out = g:turn_options()
    elseif k == "CHOICE" or k == "PAY_CHOICE" then
        for _, pair in ipairs(f.params) do out[#out + 1] = g:key(string.lower(k), tostring(pair[1])) end
    elseif k == "DRAW_PICK" then return {g:key("draw_one"), g:key("stop")}
    else
        out = g:targets(f)
        if f.minimum == 0 then out[#out + 1] = g:key("stop") end
    end
    if k == "TURN" and g.s.phase == "action" and not g:paying()
        and (not g.c.free_limit or f.free_used < g.c.free_limit) then
        for _, rule in ipairs(g.d.rules.conversions) do
            if rule.enabled and g:condition(rule.cond) and g:can_pay(rule.cost or {rule.effect})
                and (not rule.cost or g:reward_possible(rule.effect)) then out[#out + 1] = g:key("convert", rule.id) end
        end
    end
    return out
end

function M.take(g, key)
    local d, s = g.d, g.s
    local f = table.remove(s.stack)
    local p, parts = f.params, d.decode[key]
    local k, a, b = parts[1], parts[2], parts[3]
    if f.kind == "PROCEDURE_CHANCE" then g:take_search(p, parts) return end
    if f.kind == "CARD_CHANCE" then s.deck_top[1] = -1 end
    if f.kind == "PROCEDURE_CHOICE" then g:choose_solo(p, parts[#parts]) return end
    if k == "convert" then
        if f.kind == "TURN" then s.eligible = U.list(s.flipped) end
        f.free_used = f.free_used + 1
        g:push(f)
        local rule = g:item("conversions", a)
        if rule.cost then g:effects({rule.effect}) end
        g:bill(rule.cost or {rule.effect})
        return
    end
    if k == "stop" then return end
    if f.kind == "TURN" then
        s.eligible = U.list(s.flipped)
        if k == "pass" then
            s.pass_icons[2], s.passed[1] = g:industry_icons(), true
            g:schedule({U.frame("TRIGGER", {"pass"}), U.frame("PROCEDURE", {"next"})})
            return
        end
        g:push(U.stage("next"))
        if k == "card" then
            local i = g:idx("cards", a)
            local costs = g:price(i)
            s.hand[i] = s.hand[i] - 1
            g:push(U.stage("played", i - 1))
            g:bill(costs)
        elseif k == "procedure" and a == "flip" then
            local i = g:idx("tech_tiles", b)
            s.flips_used[i] = true
            g:queue_abilities(d.rules.tech_tiles[i].abilities, "on:flip")
        else
            local disc = k == "procedure"
            local space = g:item("spaces", parts[#parts - 1])
            local entry = d.slots[space.id][parts[#parts]]
            if disc then s.discs[1] = s.discs[1] - 1 end
            local frames = {U.frame("OCCUPY", {entry[1] - 1})}
            for _, list in ipairs({space.rewards, entry[2].rewards}) do
                for _, e in ipairs(list) do
                    frames[#frames + 1] = (e.op == "build" or e.op == "build_on") and U.stage("build_space", e, space.id) or U.frame("EFFECT", {e})
                end
            end
            g:schedule(frames)
            g:bill(g:space_cost(space, entry[2], disc))
        end
        return
    end
    if k == "draw_one" then f.kind = "CARD_CHANCE" g:push(f) return end
    if f.remaining > 1 then
        local params = p
        if k == "choice" or k == "pay_choice" then
            params = {}
            for _, pair in ipairs(p) do if pair[1] ~= tonumber(a) then params[#params + 1] = pair end end
        end
        g:push(U.frame(f.kind == "CARD_CHANCE" and "DRAW" or f.kind, params, f.remaining - 1, math.max(0, f.minimum - 1), f.free_used))
    end
    if k == "choice" or k == "pay_choice" then
        for _, pair in ipairs(p) do if pair[1] == tonumber(a) then g:effects({pair[2]}) break end end
    elseif k == "chance_card" or k == "discard" then
        local i = g:idx("cards", a)
        if k == "discard" then s.hand[i], s.discard_pile[i] = s.hand[i] - 1, s.discard_pile[i] + 1
        else s.draw_pile[i], s.hand[i] = s.draw_pile[i] - 1, s.hand[i] + 1 end
    elseif k == "chance_block" then
        local entry = d.blocks[a][b]
        s.block_pile[entry[1]] = false
        for _, block in ipairs(entry[2].blocks) do
            local i = d.slots[block.space][block.slot][1]
            if s.occupancy[i] == -1 then s.occupancy[i] = -2 end
        end
    elseif k == "terrain" then
        local faces = g:face_options(b)
        if #faces > 1 then g:push(U.decision("face", a, b)) else g:terrain(a, b, faces[1]) end
    elseif k == "road" then g:road(a)
    elseif k == "build" then
        local slots = g:slots_for(a, p[1])
        if #slots > 1 then g:push(U.decision("row", a, b, p[1])) else g:construct(a, b, p[1], slots[1]) end
    elseif k == "track" then
        local markers = g:markers(a)
        if #markers > 1 then g:push(U.decision("marker", a)) else g:move_marker(a, markers[1]) end
    elseif k == "target" then
        local n = U.count(s.rabbits, true)
        s.rabbits[d.cells[a]] = true
        g:push(U.frame("TRIGGER", {"on:place_rabbit"}))
        g:effects(d.cfg.rabbits[n + 1].rewards)
    else error("unknown action " .. k) end
end

return M
