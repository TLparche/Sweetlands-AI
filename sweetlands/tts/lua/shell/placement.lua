local board = sl_require("shell.board")
local actions = sl_require("shell.actions")
local util = sl_require("core.util")
local tiles = sl_require("shell.tiles")
local passing = sl_require("shell.passing")
local placement = {}
local kinds = {place_terrain="terrain", place_road="road", build="building", rabbit="rabbit"}
local function includes(list, value)
    if not list or #list == 0 then return true end
    for _, allowed in ipairs(list) do if allowed == value then return true end end
    return false
end

function placement.legal(graph, snapshot, item, selected)
    local hexes, roads = board.index(snapshot)
    local answer = {}
    local effect = item.effect
    if effect.op == "place_road" then
        for id, edge in pairs(graph.edges) do
            if not roads[id] then
                for _, h in ipairs(edge.hexes) do
                    if hexes[h].capital then answer[id] = true end
                end
                for _, e in ipairs(edge.neighbors) do
                    if roads[e] then answer[id] = true end
                end
            end
        end
    else
        for _, h in ipairs(snapshot.hexes) do
            local cell = graph.hexes[h.id]
            if effect.op == "place_terrain" and not h.terrain and not h.capital and
                (not selected or cell.terrain == selected) and includes(effect.types, cell.terrain) then
                for _, id in ipairs(cell.neighbors) do
                    if hexes[id].capital or hexes[id].terrain then answer[h.id] = true end
                end
            elseif effect.op == "build" and not h.building and
                (h.capital or (h.flipped and (not item.ready or item.ready[h.id]))) then
                answer[h.id] = true
            elseif effect.op == "rabbit" and h.building and not h.rabbit then
                answer[h.id] = true
            end
        end
    end
    return answer
end

function placement.prepare(color, item)
    if not kinds[item.effect.op] then return end
    local snapshot = board.read(color)
    item.seen, item.ready = {}, {}
    for _, h in ipairs(snapshot.hexes) do
        for _, kind in ipairs({"terrain","building","rabbit"}) do
            local guid = h[kind .. "_guid"]
            if guid then item.seen[guid] = true end
        end
        if h.flipped then item.ready[h.id] = true end
    end
    for _, r in ipairs(snapshot.roads) do item.seen[r.guid] = true end
end

local function track_markers(color, track)
    local data = board.data
    local seat = data.seats[color]
    if track == data.food_track then return {seat.progress_guid}, seat.personal, seat.food, data.food_tolerance end
    if track == data.rail_track then return seat.trains, seat.personal, seat.rail, data.rail_tolerance end
    if seat.markers and seat.markers[track] then
        return {seat.markers[track]}, data.main, data.lane_points[track], data.main_radius
    end
end

local function options(item)
    local values = {}
    for _, id in ipairs(item.effect.types or item.effect.kinds or {}) do
        local variants = (board.data.variants or {})[id]
        if variants then
            for _, variant in ipairs(variants) do table.insert(values,{id=id,guid=variant.guid,label=variant.label}) end
        else table.insert(values,{id=id}) end
    end
    return values
end

function placement.selection(item)
    local selected = options(item)[item.option or 1]
    if selected then return selected.id, selected.guid, selected.label end
end

local function mark(color, item)
    local seat = board.data.seats[color]
    local graph = board.data.graphs[seat.map]
    local group = item.effect.op == "place_road" and "edge" or "hex"
    local map = getObjectFromGUID(seat.map)
    local points = {}
    if item.effect.op == "track" then
        local markers, panel, slots, radius = track_markers(color,item.effect.track)
        if not markers then return 0 end
        map = getObjectFromGUID(panel)
        for _, guid in ipairs(markers) do
            local level = passing.track_position(getObjectFromGUID(guid),map,slots,radius)
            for _, s in ipairs(slots) do
                if level and s.position > level and s.position <= level+item.remaining then
                    table.insert(points,{s.x,s.z})
                end
            end
        end
    elseif item.effect.op == "take_disc" then
        points[1] = board.data.stage_local
    else
        local ids = placement.legal(graph, board.read(color), item, placement.selection(item))
        for _, id in ipairs(util.keys(ids)) do table.insert(points,graph.points[group][id]) end
    end
    local map_guid = map.getGUID()
    local lines = map.getVectorLines()
    for _, p in ipairs(points) do
        lines[#lines+1] = {color={0.2,1,0.4}, thickness=0.035,
            points={{p[1]-0.045,0.21,p[2]},{p[1]+0.045,0.21,p[2]}}}
    end
    map.setVectorLines(lines)
    Wait.time(function()
        local target = getObjectFromGUID(map_guid)
        if not target then return end
        local current = target.getVectorLines()
        for i = #current, 1, -1 do
            local line = current[i]
            local a = line and line.points and line.points[1]
            if a and line.thickness and math.abs(line.thickness-0.035)<0.001 then
                for j, p in ipairs(points) do
                    if math.abs((a.x or a[1])-p[1]+0.045)<0.001 and
                        math.abs((a.z or a[3])-p[2])<0.001 then
                        table.remove(current,i)
                        table.remove(points,j)
                        break
                    end
                end
            end
        end
        target.setVectorLines(current)
    end, 6)
    return #points
end

local function reserve(color, kind, selected)
    local seat = board.data.seats[color]
    local personal = getObjectFromGUID(seat.personal)
    local zone = getObjectFromGUID(seat.character_zone)
    if not personal or not zone then return end
    local found = {}
    for _, obj in ipairs(zone.getObjects(true)) do
        local p = board.piece(obj)
        if p and p.kind == kind and (not selected or p.id == selected) then
            local pos = personal.positionToLocal(obj.getPosition())
            local rank
            local ordered = selected and selected == board.data.lab_id
            if ordered then
                rank = passing.track_position(obj,personal,seat.labs,board.data.food_tolerance)
            end
            if not ordered or rank then
                table.insert(found, {obj=obj, x=pos.x, z=pos.z, rank=rank})
            end
        end
    end
    table.sort(found, function(a,b)
        if a.rank and b.rank then return a.rank < b.rank end
        if kind == "rabbit" then return a.x > b.x end
        if a.z ~= b.z then return a.z > b.z end
        return a.x > b.x
    end)
    if not found[1] then return end
    if kind == "rabbit" then
        local food = getObjectFromGUID(seat.progress_guid)
        if not food then return end
        local p = personal.positionToLocal(food.getPosition())
        if found[1].x < p.x - board.data.food_tolerance then return end
    end
    return found[1].obj
end

local function fetch(color, item)
    local data, seat = board.data, board.data.seats[color]
    local selected, variant = placement.selection(item)
    local kind = kinds[item.effect.op]
    local map = getObjectFromGUID(seat.map)
    local pos = map.positionToWorld({data.stage_local[1],1.5,data.stage_local[2]})
    local source
    if item.effect.op == "track" then
        local markers = track_markers(color,item.effect.track)
        for _, guid in ipairs(markers or {}) do
            local marker = getObjectFromGUID(guid)
            if marker then marker.highlightOn({0.2,1,0.4},6) end
        end
        mark(color, item)
        return
    elseif item.effect.op == "take_disc" then source = data.disc_bag
    elseif kind == "building" or kind == "rabbit" then
        local obj = reserve(color, kind, selected)
        if obj then obj.setPositionSmooth(pos); return end
    else
        for _, supply in ipairs(seat.supplies) do
            if supply.kind == kind and (not selected or supply.id == selected) then source = supply.guid; break end
        end
        if not source and kind == "terrain" then
            for _, guid in ipairs(util.keys(data.samples)) do
                local piece, obj = data.samples[guid], getObjectFromGUID(guid)
                if piece.kind == kind and piece.id == selected and obj and (not variant or variant == guid) then
                    local at = obj.getPosition()
                    local origin = data.loose and data.loose[guid]
                    if origin and (at.x-origin[1])^2+(at.z-origin[2])^2 < 0.3 then
                        obj.setPositionSmooth(pos); return
                    end
                end
            end
        end
    end
    local bag = source and getObjectFromGUID(source)
    if bag then bag.takeObject({position=pos,callback_function=function(token)
        if item.effect.op == "take_disc" and token then
            for i, pending in ipairs(actions.queue(color).items) do
                if item == pending then actions.placement(color,i,false); break end
            end
        end
    end})
    else actions.warn(color, "공급 위치 또는 이동할 말을 확인하세요") end
end

function placement.click(color, item, command)
    if not item then return end
    if command == "select" then
        item.option = (item.option or 1) % math.max(1,#options(item)) + 1
    elseif command == "marks" then
        local count = mark(color, item)
        actions.warnings[color] = "가능 위치 " .. count
    elseif command == "fetch" then fetch(color, item) end
end

local function decrement(color, snapshot, piece, guid, id)
    local items = actions.queue(color).items
    local matched
    local prior = util.copy(snapshot)
    if piece.kind == "road" then
        for i,r in ipairs(prior.roads) do if r.guid == guid then table.remove(prior.roads,i); break end end
    else
        local cells = board.index(prior)
        cells[id][piece.kind] = nil
    end
    for i, item in ipairs(items) do
        if kinds[item.effect.op] == piece.kind and includes(item.effect.types or item.effect.kinds, piece.id) then
            if item.seen and not item.seen[guid] and
                placement.legal(board.data.graphs[board.data.seats[color].map],prior,item,piece.id)[id] then
                item.seen[guid] = true
                matched = matched or i
            end
        end
    end
    if matched then actions.placement(color, matched, false) end
end

local flights = {}
local picked = {}
local chain = sl_require("core.chain")
local function pending_track(color, guid)
    if not board.data.seats[color] then return end
    for i,item in ipairs(actions.queue(color).items) do
        if item.effect.op == "track" then
            local markers,panel,slots,radius = track_markers(color,item.effect.track)
            if markers and includes(markers,guid) then
                return i, item, passing.track_position(getObjectFromGUID(guid),getObjectFromGUID(panel),slots,radius)
            end
        end
    end
end
chain("onObjectPickUp", function(color, obj)
    local guid = obj.getGUID()
    flights[guid] = nil
    local _,item,level = pending_track(color,guid)
    picked[guid] = item and level and {item=item, level=level} or nil
    if board.data.seats[color] then
        for _, old in ipairs(actions.queue(color).items) do
            if kinds[old.effect.op] and not old.seen then placement.prepare(color,old) end
        end
    end
end)
chain("onObjectDrop", function(player, obj)
    local piece = board.piece(obj)
    if not piece and not picked[obj.getGUID()] then return end
    local guid, flight = obj.getGUID(), {}
    flights[guid] = flight
    local function settled()
        if flights[guid] ~= flight then return end
        flights[guid] = nil
        local current = getObjectFromGUID(guid)
        if not current or current.held_by_color then return end
        local start = picked[guid]
        picked[guid] = nil
        if start then
            local i,item,level = pending_track(player,guid)
            if item == start.item and level then
                item.progress = item.progress or {}
                local from = math.max(start.level,item.progress[guid] or start.level)
                item.progress[guid] = math.max(from,level)
                for step = 1, math.min(level-from,item.remaining) do actions.placement(player,i,false) end
            end
            return
        end
        for _, color in ipairs(util.keys(board.data.seats)) do
            local id = board.locate(color, current, piece.kind == "road" and "edge" or "hex")
            if id then
                local snapshot = board.read(color)
                if #snapshot.warnings == 0 then
                    decrement(color, snapshot, piece, guid, id)
                    tiles.drop(color, snapshot, piece.kind, id)
                    actions.changed("board")
                else actions.warn(color, table.concat(snapshot.warnings, " · ")) end
                return
            end
        end
    end
    Wait.condition(settled, function()
        local current = getObjectFromGUID(guid)
        return not current or current.resting or flights[guid] ~= flight
    end, 3, settled)
end)
return placement
