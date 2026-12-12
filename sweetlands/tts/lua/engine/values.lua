local U = sl_require("engine.common")
local M = {}

function M.position(g, key)
    return g.s.tracks[g:idx("tracks", key)]
end

function M.industry_icons(g)
    local i = g:idx("tracks", g.d.cfg.industry)
    local total = 0
    for _, pos in ipairs({g.s.tracks[i], g.s.second[i]}) do
        for n, level in pairs(g.d.levels[i]) do
            if n <= pos then total = total + (level.icons or 0) end
        end
    end
    return total
end

function M.owned_icons(g, key)
    local n = U.count(g.d.rules.characters[g.s.characters[1] + 1].icons, key)
    for i, total in ipairs(g.s.tableau) do
        if total > 0 then n = n + (g.d.data.icons[i][key] or 0) * total end
    end
    return n
end

local function components(g, occupied)
    local groups = {}
    for start in pairs(occupied) do
        if occupied[start] then
            local queue, group = {start}, {}
            occupied[start] = false
            while #queue > 0 do
                local h = table.remove(queue)
                group[#group + 1] = h
                for _, neighbor in ipairs(g.d.data.neighbors[h]) do
                    local j = neighbor + 1
                    if occupied[j] then
                        occupied[j] = false
                        queue[#queue + 1] = j
                    end
                end
            end
            groups[#groups + 1] = group
        end
    end
    return groups
end

function M.metric(g, key)
    local q = g:item("selectors", key)
    local m, s, d = q.metric, g.s, g.d
    local n = 0
    if m == "placed_terrain" or m == "flipped_terrain" or m == "placed_buildings" then
        local terrain = q.terrain and g:idx("terrain_types", q.terrain) - 1
        if terrain and U.contains(d.data.special_terrain, terrain) then return 0 end
        local building = q.building and g:idx("buildings", q.building) - 1
        for h, v in ipairs(s.terrain) do
            if (not terrain or v == terrain) and
                ((m == "placed_buildings" and s.buildings[h] >= 0 and (not building or s.buildings[h] == building))
                or (m ~= "placed_buildings" and v >= 0 and (m ~= "flipped_terrain" or s.flipped[h]))) then n = n + 1 end
        end
    elseif m == "income" or m == "holding" or m == "collection_size" then
        if m == "holding" and g.c.pool_final_resources and s.phase == "endgame" and q.resource == d.cfg.money then
            return U.sum(s.resources)
        end
        return (m == "income" and s.income or s.resources)[g:idx("resources", q.resource)]
    elseif m == "score" then return s.points[g:idx("score_kinds", q.score)]
    elseif m == "diamonds" then return s.diamonds[1]
    elseif m == "placed_roads" then return U.count(s.roads, true)
    elseif m == "placed_rabbits" then return U.count(s.rabbits, true)
    elseif m == "round_draw" then return d.rules.rounds.draw[s.round]
    elseif m == "active_draw_areas" then return U.count(s.active_zones, true)
    elseif m == "track_position" then return g:position(q.track)
    elseif m == "score_band" then
        for _, band in ipairs(g:item("tracks", q.track).bands) do
            if g:position(q.track) >= band then n = n + 1 end
        end
    elseif m == "city_components" then
        local occupied = {}
        for i, v in ipairs(s.buildings) do occupied[i] = v >= 0 end
        for _, component in ipairs(components(g, occupied)) do
            local kinds, count = {}, 0
            for _, i in ipairs(component) do
                local kind = s.buildings[i]
                if not kinds[kind] then kinds[kind], count = true, count + 1 end
            end
            if count >= d.cfg.city_kinds then n = n + 1 end
        end
    elseif m == "connected_ports" then
        local occupied = {}
        for i, v in ipairs(s.terrain) do occupied[i] = v >= 0 end
        if g.c.connected_ports then
            for _, h in ipairs(d.data.capitals) do occupied[h + 1] = true end
            local groups = components(g, occupied)
            occupied = {}
            for _, group in ipairs(groups) do
                for _, h in ipairs(d.data.capitals) do
                    if U.contains(group, h + 1) then
                        for _, i in ipairs(group) do occupied[i] = true end
                        break
                    end
                end
            end
        end
        for _, port in ipairs(d.data.ports) do
            for _, h in ipairs(port) do if occupied[h + 1] then n = n + 1 break end end
        end
    elseif m == "cap_city_score" then return g.c.cap_city_score and 1 or 0
    elseif m == "largest_terrain_count" then
        local counts = {}
        for _, t in ipairs(s.terrain) do
            if t >= 0 and not U.contains(d.data.special_terrain, t) then
                counts[t] = (counts[t] or 0) + 1
                n = math.max(n, counts[t])
            end
        end
    elseif m == "all_used_cards" then
        local wild = false
        if g.c.include_wild and q.color then
            for _, color in pairs(d.cfg.columns) do if color == q.color then wild = true break end end
        end
        for i, v in ipairs(s.tableau) do
            local card = d.rules.cards[i]
            if v > 0 and (not q.color or card.color == q.color or (wild and card.color == d.cfg.wild))
                and (not q.icon or d.data.icons[i][q.icon]) then n = n + v end
        end
    elseif m == "owned_icons" then return g:owned_icons(q.icon)
    elseif m == "automated_cards" then
        for _, v in ipairs(s.installed) do
            if v >= 0 and (not q.color or d.cfg.columns[d.data.groups[v + 1]] == q.color) then n = n + 1 end
        end
    elseif m == "smallest_automated_column" or m == "minimum_color_step_sum" then
        for i, group in ipairs(d.data.groups) do
            local v = 0
            if m == "smallest_automated_column" then v = U.count(s.installed, i - 1)
            else
                for j, track in ipairs(d.rules.tracks) do if track.group == group then v = v + s.tracks[j] end end
            end
            if i == 1 or n > v then n = v end
        end
    elseif m == "event_count" then return s.modifiers[q.flag] or 0
    elseif m == "passed_industry_icons" or m == "industry_points_this_pass" then
        return g:industry_icons() - ((not g.c.cumulative_industry and s.passed[1]) and s.pass_icons[1] or 0)
    elseif m == "satisfied_tower_requirements" then
        local row = g:row(q.building)
        if #g:available_slots(row) > 0 and g:condition(row.requires) then
            for h = 1, #s.terrain do if g:build_site(h) then return 1 end end
        end
    else error("unknown selector " .. m) end
    return n
end

function M.quantity(g, e)
    if type(e) == "number" then return e end
    if e.count then return g:metric(e.count) end
    if e.level then return g:position(e.level) end
    if e.mul then return g:quantity(e.mul[1]) * g:quantity(e.mul[2]) end
    if e.floor_div then return math.floor(g:quantity(e.floor_div[1]) / e.floor_div[2]) end
    if e.sub then return math.max(0, g:quantity(e.sub[1]) - g:quantity(e.sub[2])) end
    local values = assert(e.min or e.max, "unknown quantity")
    local n = g:quantity(values[1])
    for i = 2, #values do n = (e.min and math.min or math.max)(n, g:quantity(values[i])) end
    return n
end

function M.amount(g, expr)
    local n = g:quantity(expr)
    assert(n >= 0, "negative amount")
    return n
end

function M.condition(g, c)
    if not c then return true end
    if c.test == "compare" then
        local a, b = g:quantity(c.left), g:quantity(c.right)
        return ({eq = a == b, ne = a ~= b, lt = a < b, le = a <= b, gt = a > b, ge = a >= b})[c.cmp]
    elseif c.test == "holding" then return g.s.resources[g:idx("resources", c.resource)] >= c.at_least
    elseif c.test == "level" then return g:position(c.track) >= c.at_least
    elseif c.test == "round" then return g.s.round == c.number
    elseif c.test == "players" then return c.number == 1
    else
        local all = c.test == "all"
        for _, child in ipairs(c.conditions) do if g:condition(child) ~= all then return not all end end
        return all
    end
end

function M.active(g, a)
    return g:condition(a.cond) and (not a.requires_building or U.contains(g.s.buildings, g:idx("buildings", a.requires_building) - 1))
end

function M.repetitions(g, e)
    if e.times then return g:amount(e.times) end
    return g:metric(e.per)
end

local function delta(g, key, e)
    if e.op == "modifier" and key == e.target then return g:quantity(e.delta) end
    if e.op == "if" then
        local branch = e["else"]
        if g:condition(e.cond) then branch = e["then"] end
        return branch and delta(g, key, branch) or 0
    end
    if e.op == "repeat" then return g:repetitions(e) * delta(g, key, e.effect) end
    local n = 0
    for _, child in ipairs(e.effects or {}) do n = n + delta(g, key, child) end
    return n
end

function M.modifier(g, key)
    local s, n = g.s, g.s.modifiers[key] or 0
    for _, entry in ipairs(g.d.passive) do
        local section, i, a = entry[1], entry[2], entry[3]
        if (a.effect.op ~= "modifier" or a.effect.target == key) and (section ~= "cards" or g.c.card_effects ~= "skip") then
            local count
            if section == "characters" then count = s.characters[1] == i - 1 and 1 or 0
            elseif section == "personal_boards" then count = s.boards[1] == i - 1 and 1 or 0
            elseif section == "buildings" then count = U.count(s.buildings, i - 1)
            else count = (section == "cards" and s.tableau or s[section])[i] end
            if count > 0 and g:active(a) then n = n + count * delta(g, key, a.effect) end
        end
    end
    return n
end

return M
