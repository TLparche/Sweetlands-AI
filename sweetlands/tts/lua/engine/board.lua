local U = sl_require("engine.common")
local M = {}

function M.face_options(g, key)
    local out = {}
    local unlimited = not g.c.finite_special_supply and U.contains(g.d.data.special_terrain, g:idx("terrain_types", key) - 1)
    for _, i in ipairs(g.d.data.faces[key] or {}) do
        local supply = g.d.cfg.faces[i + 1].supply
        if not supply or unlimited or U.count(g.s.face, i) < supply then
            out[#out + 1] = i
        end
    end
    return out
end

function M.row(g, kind)
    return assert(g.d.rows[g.s.boards[1] + 1][kind])
end

function M.available_slots(g, row)
    local i = g:idx("buildings", row.building)
    local supply = g.d.rules.buildings[i].supply
    local slots = {}
    if supply then
        local taken = U.count(g.s.buildings, i - 1)
        for _, f in ipairs(g.s.stack) do
            local stage = f.params[1]
            if f.kind == "PROCEDURE" and stage[1] == "place_building" and stage[2] == row.building then
                taken = taken + 1
            end
        end
        if taken >= supply then return slots end
    end
    for _, slot in ipairs(row.slots) do
        if not g.s.row_taken[g.d.row_slots[row.building][slot.id]] then
            slots[#slots + 1] = slot
            if row.pick ~= "any" then break end
        end
    end
    return slots
end

function M.build_cost(g, row, slot, space)
    if space == U.null and not g.c.pay_bonus_build then return {} end
    local d = g.d
    local adjustments = {[d.cfg.wood] = g:modifier("build.wood_cost"), [d.cfg.iron] = g:modifier("build.iron_cost")}
    local fees = space ~= U.null and g:item("spaces", space).build_surcharge
    local b = g:item("buildings", row.building)
    local result = {}
    for _, e in ipairs((b.row_cost and slot.cost or b.cost) or {}) do
        if e.op == "pay" then
            local res = {}
            for k, q in pairs(e.res) do res[k] = math.max(0, g:amount(q) + (adjustments[k] or 0)) end
            result[#result + 1] = {op = "pay", res = res}
        else result[#result + 1] = e end
    end
    if fees and g.c.surcharge_each then result[#result + 1] = {op = "pay", res = fees} end
    return result
end

function M.slots_for(g, kind, space)
    local row, slots = g:row(kind), {}
    if g:condition(row.requires) then
        for _, slot in ipairs(g:available_slots(row)) do
            if g:can_pay(g:build_cost(row, slot, space)) then slots[#slots + 1] = slot end
        end
    end
    return slots
end

function M.markers(g, key)
    local i = g:idx("tracks", key)
    local t, limit = g.d.rules.tracks[i], g.d.data.track_limit[i]
    local out = {}
    for j, pos in ipairs({g.s.tracks[i], g.s.second[i]}) do
        if pos == limit then
            if #t.overflow > 0 then out[#out + 1] = j - 1 end
        elseif pos >= 0 then
            local level = g.d.levels[i][pos + 1]
            if (not level or g:condition(level.gate)) and (pos + 1 ~= limit or g:can_pay(t.final_entry_cost)) then
                out[#out + 1] = j - 1
            end
        end
    end
    return out
end

function M.move_marker(g, key, m)
    local i = g:idx("tracks", key)
    local row = m == 0 and g.s.tracks or g.s.second
    local pos, t, limit = row[i], g.d.rules.tracks[i], g.d.data.track_limit[i]
    if pos == limit then g:effects(t.overflow) return end
    row[i] = pos + 1
    local level = g.d.levels[i][pos + 1]
    if level and (not level.marker or m == level.marker) then g:effects(level.rewards) end
    if pos + 1 == limit then g:bill(t.final_entry_cost) end
end

function M.build_site(g, h)
    if g.s.buildings[h] >= 0 or not (U.contains(g.d.data.capitals, h - 1) or g.s.eligible[h]) then return false end
    for _, f in ipairs(g.s.stack) do
        local stage = f.params[1]
        if f.kind == "PROCEDURE" and stage[1] == "place_building" and g.d.cells[stage[3]] == h then return false end
    end
    return true
end

function M.target_site(g, h)
    local n = U.count(g.s.rabbits, true)
    local next_slot = g.d.cfg.rabbits[n + 1]
    return next_slot and g:position(g.d.cfg.food) >= next_slot.position and g.s.buildings[h] >= 0 and not g.s.rabbits[h]
end

function M.face_rewards(g, h)
    if U.contains(g.d.data.capitals, h - 1) then return g.d.rules.maps[1].sides[1].capital_rewards or {} end
    return g.d.cfg.faces[g.s.face[h] + 1].rewards
end

function M.flip_rewards(g, h)
    local s = g.s
    if s.face[h] < 0 or s.flipped[h] then return {} end
    for _, e in ipairs(g.d.data.incident[h]) do
        if s.roads[e + 1] then
            s.flipped[h] = true
            if g.c.special_on_placement and U.contains(g.d.data.special_terrain, s.terrain[h]) then return {} end
            return g:face_rewards(h)
        end
    end
    return {}
end

function M.zones(g)
    local n = 0
    for i, zone in ipairs(g.d.data.zones) do
        if not g.s.active_zones[i] then
            local occupied = false
            for _, h in ipairs(zone[1]) do if g.s.face[h + 1] >= 0 then occupied = true break end end
            if occupied then
                for _, e in ipairs(zone[2]) do
                    if g.s.roads[e + 1] then
                        g.s.active_zones[i], n = true, n + 1
                        break
                    end
                end
            end
        end
    end
    if n > 0 then g:push(U.frame("DRAW", {}, n)) end
end

function M.terrain(g, key, t, face)
    local h = g.d.cells[key]
    g.s.face[h], g.s.terrain[h] = face, g:idx("terrain_types", t) - 1
    g:zones()
    g:effects(g:flip_rewards(h))
    g:effects(g.d.tiles[h].bonus)
    if g.c.special_on_placement and U.contains(g.d.data.special_terrain, g.s.terrain[h]) then g:effects(g:face_rewards(h)) end
end

function M.road(g, key)
    local i = g.d.edges[key]
    g.s.roads[i] = true
    g:zones()
    local rewards = {}
    for _, h in ipairs(g.d.data.edge_cells[i]) do U.extend(rewards, g:flip_rewards(h + 1)) end
    g:effects(rewards)
end

function M.construct(g, k, key, space, slot)
    local costs = g:build_cost(g:row(k), slot, space)
    g.s.row_taken[g.d.row_slots[k][slot.id]] = true
    local stack = g.s.stack
    local pos = #stack
    while pos > 0 and stack[pos].kind == "BUILD" do pos = pos - 1 end
    while pos > 0 and stack[pos].kind == "PROCEDURE" and stack[pos].params[1][1] == "place_building" do pos = pos - 1 end
    table.insert(stack, pos + 1, U.stage("place_building", k, key))
    while pos > 0 and stack[pos].kind == "PROCEDURE" and stack[pos].params[1][1] == "row_rewards" do pos = pos - 1 end
    table.insert(stack, pos + 1, U.stage("row_rewards", k, slot.id))
    g:bill(costs)
end

function M.place_building(g, k, key)
    local i, h = g:idx("buildings", k), g.d.cells[key]
    g.s.buildings[h] = i - 1
    g:push(U.frame("TRIGGER", {"on:build"}))
    g:queue_abilities(g.d.rules.buildings[i].abilities, "immediate")
    g:effects(g:face_rewards(h))
end

return M
