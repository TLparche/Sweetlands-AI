local board = sl_require("shell.board")
local actions = sl_require("shell.actions")
local effects = sl_require("core.effects")
local util = sl_require("core.util")
local json = sl_require("core.json")
local passing = {}
local previews, confirmed = {}, {}

local function flood(start, graph, visited, allowed)
    local queue = {start}
    visited[start] = true
    local index = 1
    while index <= #queue do
        for _, id in ipairs(graph.hexes[queue[index]].neighbors) do
            if not visited[id] and allowed(id) then
                visited[id] = true
                table.insert(queue, id)
            end
        end
        index = index + 1
    end
    return queue
end

local function board_counts(snapshot, graph, config)
    local cells = board.index(snapshot)
    local visited, connected, buildings, terrain = {}, {}, {}, {}
    local m = {city_components=0, connected_ports=0, largest_terrain_count=0,
        placed_buildings=0, placed_rabbits=0, placed_terrain=0, placed_roads=#snapshot.roads,
        cap_city_score=config.cap_city_score == false and 0 or 1}
    for _, h in ipairs(snapshot.hexes) do
        if h.building then
            buildings[h.building] = (buildings[h.building] or 0) + 1
            m.placed_buildings = m.placed_buildings + 1
            if not visited[h.id] then
                local kinds = {}
                for _, id in ipairs(flood(h.id, graph, visited, function(k) return cells[k].building end)) do
                    kinds[cells[id].building] = true
                end
                if #util.keys(kinds) >= config.city_kinds then m.city_components = m.city_components + 1 end
            end
        end
        if h.capital and not connected[h.id] then
            flood(h.id, graph, connected, function(id) return cells[id].terrain or cells[id].capital end)
        end
        if h.terrain then
            terrain[h.terrain] = (terrain[h.terrain] or 0) + 1
            m.placed_terrain = m.placed_terrain + 1
            m.largest_terrain_count = math.max(m.largest_terrain_count, terrain[h.terrain])
        end
        if h.rabbit then m.placed_rabbits = m.placed_rabbits + 1 end
    end
    for _, port in ipairs(config.ports) do
        for _, h in ipairs(port) do
            if connected[h] then m.connected_ports = m.connected_ports + 1; break end
        end
    end
    return m, buildings
end

local compares = {
    eq=function(a,b) return a == b end, ge=function(a,b) return a >= b end,
    gt=function(a,b) return a > b end, le=function(a,b) return a <= b end,
    lt=function(a,b) return a < b end
}

local function quantity(q, counts)
    if type(q) == "number" then return q end
    if q.count then return counts[q.count] end
    local args = q.mul or q.min or q.max or q.floor_div
    if not args then return end
    local n = quantity(args[1], counts)
    for i = 2, #args do
        local b = quantity(args[i], counts)
        if n == nil or b == nil then return end
        if q.mul then n = n * b
        elseif q.min then n = math.min(n,b)
        elseif q.max then n = math.max(n,b)
        else n = math.floor(n/b) end
    end
    return n
end

local function evaluate(e, counts, row, context)
    if e.op == "if" then
        local c = e.cond
        if c.test == "compare" and compares[c.cmp] then
            local a,b = quantity(c.left, counts), quantity(c.right, counts)
            if a ~= nil and b ~= nil then
                if compares[c.cmp](a,b) then evaluate(e["then"], counts, row, context)
                elseif e["else"] then evaluate(e["else"], counts, row, context) end
                return
            end
        end
    elseif e.op == "points" then
        local result = effects.evaluate(e, {counts=counts, score_counters=context})
        if #result.unsupported == 0 then
            for id, v in pairs(result.deltas) do row.deltas[id] = (row.deltas[id] or 0) + v end
            return
        end
    elseif e.op == "seq" then
        for _, sub in ipairs(e.effects) do evaluate(sub, counts, row, context) end
        return
    end
    row.manual = true
end

function passing.calculate(snapshot, graph, facts, config, counters)
    local metrics, buildings = board_counts(snapshot, graph, config)
    for k,v in pairs(facts.metrics or {}) do metrics[k] = v end
    local counts = {}
    for _, selector in ipairs(config.selectors) do
        local n = metrics[selector.metric]
        if selector.building then n = buildings[selector.building] or 0
        elseif selector.resource then n = (facts.income or {})[selector.resource] end
        counts[selector.id] = n
    end
    local rows = {}
    for _, rule in ipairs(config.passing) do
        local row = {id=rule.id, label=rule.label, deltas={}}
        local e = rule.effect
        if e.op == "collect" then
            local owned = facts.owned[e.section]
            if not owned then row.manual = true end
            for _, id in ipairs(owned or {}) do
                local list = (config.abilities[e.section] or {})[id]
                if not list then row.manual = true end
                for _, a in ipairs(list or {}) do
                    if not a.requires_building or buildings[a.requires_building] then
                        evaluate(a.effect, counts, row, counters)
                    end
                end
            end
        else
            local values = counts
            if config.cap_city_table and e.op == "if" then
                local key = e.cond.left and e.cond.left.count
                local selector
                for _, s in ipairs(config.selectors) do if s.id == key then selector=s end end
                if selector and selector.metric == "city_components" then
                    local branch, maximum = e, nil
                    while branch and branch.op == "if" and branch.cond.cmp == "eq"
                        and branch.cond.left.count == key and type(branch.cond.right) == "number" do
                        maximum = math.max(maximum or branch.cond.right, branch.cond.right)
                        branch = branch["else"]
                    end
                    if maximum and counts[key] > maximum and branch and branch.op == "manual" then
                        values = util.copy(counts)
                        values[key] = maximum
                    end
                end
            end
            evaluate(e, values, row, counters)
        end
        table.insert(rows, row)
    end
    return rows
end

local function track_position(token, panel, slots, tolerance)
    if not token or not panel then return end
    local p = panel.positionToLocal(token.getPosition())
    if math.abs(p.y) > board.data.tolerance.height then return end
    local best, distance
    for _, s in ipairs(slots) do
        local d = (s.x-p.x)^2 + (s.z-p.z)^2
        if d <= tolerance^2 and (not distance or d < distance) then best,distance=s.position,d end
    end
    return best, p
end
passing.track_position = track_position

local function support(seat, data)
    local panel = getObjectFromGUID(data.support_board)
    local marker = getObjectFromGUID(seat.support_marker)
    if not panel or not marker then return end
    local pos = panel.positionToLocal(marker.getPosition())
    local column
    for _, s in ipairs(panel.getSnapPoints()) do
        if math.abs(pos.x-s.position.x) <= data.support_lane and
            math.abs(pos.z-s.position.z) <= data.support_lane then column = s.position.x; break end
    end
    if not column then return end
    local result = {}
    for guid, id in pairs(data.support) do
        local tile = getObjectFromGUID(guid)
        if tile then
            local p = panel.positionToLocal(tile.getPosition())
            if math.abs(p.x-column) <= data.support_lane and math.abs(p.z) <= data.support_extent then
                table.insert(result,id)
            end
        end
    end
    return result
end

local function card_count(obj)
    if obj.type == "Deck" then return obj.getQuantity() end
    return obj.type == "Card" and 1 or 0
end

local function observe(color)
    local data = board.data
    local seat = data.seats[color]
    local panel = getObjectFromGUID(seat.personal)
    local facts = {metrics={}, income={}, owned={support_tiles=support(seat,data)}}
    local ip = 0
    for _, guid in ipairs(seat.trains) do
        local level,p = track_position(getObjectFromGUID(guid), panel, seat.rail, data.rail_tolerance)
        if level then
            for at,n in pairs(data.thresholds) do if tonumber(at) <= level then ip = ip + n end end
        elseif not p or (p.x-data.rail_reserve[1])^2+(p.z-data.rail_reserve[2])^2 > data.rail_reserve_tolerance^2 then
            ip = nil; break
        end
    end
    facts.metrics.passed_industry_icons = ip
    facts.metrics.industry_points_this_pass = ip
    facts.metrics.track_position = track_position(getObjectFromGUID(seat.progress_guid), panel, seat.food, data.food_tolerance)
    local zone = getObjectFromGUID(seat.character_zone)
    if zone then
        local tech, characters, used = {}, {}, 0
        for _, obj in ipairs(zone.getObjects(true)) do
            local id = data.tech[obj.getGUID()]
            if id then table.insert(tech,id)
            elseif obj.hasTag(data.tech_tag) and not data.other_tech[obj.getGUID()] then table.insert(tech,"?") end
            if obj.hasTag(data.character_tag) then table.insert(characters, data.characters[obj.getName()] or "?") end
            used = used + card_count(obj)
        end
        table.sort(tech)
        facts.owned.tech_tiles, facts.owned.characters = tech, characters
        facts.metrics.all_used_cards = used
    end
    local minimum
    for _, guid in ipairs(seat.columns) do
        local column = getObjectFromGUID(guid)
        if not column then minimum=nil; break end
        local count = 0
        for _, obj in ipairs(column.getObjects(true)) do count=count+card_count(obj) end
        minimum = math.min(minimum or count, count)
    end
    facts.metrics.smallest_automated_column = minimum
    local lowest
    for _, pair in ipairs(data.track_pairs or {}) do
        local sum = 0
        for _, track in ipairs(pair) do
            local level = track_position(getObjectFromGUID(seat.markers[track]), getObjectFromGUID(data.main),
                data.lane_points[track], data.main_radius)
            if not level then sum=nil; break end
            sum = sum + level
        end
        if not sum then lowest=nil; break end
        lowest = math.min(lowest or sum,sum)
    end
    facts.metrics.minimum_color_step_sum = lowest
    for _, selector in ipairs(data.selectors) do
        if selector.resource then
            local ok,n = pcall(SL.counters.read, color, "income." .. selector.resource)
            if ok then facts.income[selector.resource] = n end
        end
    end
    return facts
end

local function preview(color)
    local snapshot = board.read(color)
    assert(#snapshot.warnings == 0, "겹친 배치를 확인하세요")
    local data = board.data
    local rows = passing.calculate(snapshot, data.graphs[data.seats[color].map], observe(color), data, SL_DATA.score_counters)
    local round = assert(actions.round(), "라운드 마커 확인 필요")
    return {round=round, rows=rows}
end

passing.preview = preview
function passing.save() return confirmed end
function passing.restore(saved)
    confirmed = {}
    for color, rounds in pairs(saved) do
        confirmed[color] = type(rounds) == "table" and rounds or {[tostring(rounds)]=true}
    end
end
function passing.undo(row)
    if row.kind == "pass" and confirmed[row.color] then confirmed[row.color][tostring(row.round)] = nil end
end

function passing.click(color, confirm)
    local ok, current = pcall(preview, color)
    if not ok then previews[color]=nil; actions.warn(color,tostring(current)); return end
    local key = tostring(current.round)
    confirmed[color] = confirmed[color] or {}
    if confirmed[color][key] then
        previews[color]=nil; actions.warn(color,"이번 라운드 점수는 이미 반영했습니다"); return
    end
    local old = previews[color]
    previews[color] = current
    if not confirm then return end
    if not old or json.encode(old) ~= json.encode(current) then
        actions.warn(color,"내역이 바뀌었습니다. 다시 확인하세요"); return
    end
    local total = {}
    for _, row in ipairs(current.rows) do
        for k,v in pairs(row.deltas) do if v ~= 0 then total[k] = (total[k] or 0)+v end end
    end
    if actions.apply(color,{deltas=total,pending={},choices={},unsupported={},draws=0},"pass","패스") then
        confirmed[color][key], previews[color] = true, nil
        actions.changed("pass")
    end
end

function passing.render(color, prefix, set, show, expanded)
    local current = previews[color]
    show("confirm", expanded and current, 28)
    if not expanded or not current then
        show("breakdown", false)
        return
    end
    local lines = {}
    for _, row in ipairs(current and current.rows or {}) do
        local parts = {}
        for _, id in ipairs(util.keys(row.deltas)) do
            table.insert(parts,(SL_DATA.labels[id] or id) .. " " .. row.deltas[id])
        end
        if row.manual then table.insert(parts,"수동 확인") end
        table.insert(lines,row.label .. " · " .. (#parts > 0 and table.concat(parts," / ") or "0"))
    end
    if current then
        local reference = board.calculator(color)
        if reference.total then table.insert(lines,"원본 계산기 · 마지막 종료 점수 " .. reference.total) end
    end
    set(prefix .. "breakdown","text",table.concat(lines,"\n"))
    show("breakdown", true, #lines * 22 + 6)
    set(prefix .. "confirm","interactable",current ~= nil)
end
return passing
