local json = sl_require("core.json")
local util = sl_require("core.util")
local state = sl_require("shell.state")
local data = SL_DATA.board
local board = {data=data}

function board.nearest(points, p, tolerance)
    local best, distance
    for id, v in pairs(points) do
        local d = (v[1]-p.x)^2 + (v[2]-p.z)^2
        if d <= tolerance^2 and (not distance or d < distance or (d == distance and id < best)) then
            best, distance = id, d
        end
    end
    return best
end

function board.piece(obj)
    local guid = obj.getGUID()
    if data.tokens[guid] then return data.tokens[guid] end
    if obj.getCustomObject then
        local custom = obj.getCustomObject()
        if custom then
            local piece = data.assets[custom.image] or data.assets[custom.mesh]
            if piece then return piece end
        end
    end
    for _, tag in ipairs(obj.getTags()) do
        local piece = data.tag_kinds[tag]
        if piece then return piece end
    end
end

function board.locate(color, obj, group)
    local guid = data.seats[color].map
    local map = getObjectFromGUID(guid)
    if not map then return end
    local local_pos = map.positionToLocal(obj.getPosition())
    if local_pos.y < -0.2 or local_pos.y > data.tolerance.height then return end
    return board.nearest(data.graphs[guid].points[group], local_pos, data.tolerance[group])
end

function board.read(color)
    local seat = data.seats[color]
    local map = assert(getObjectFromGUID(seat.map), "영지 A면 확인 필요")
    local graph = data.graphs[seat.map]
    local result = {map=data.map_id, side=data.side, hexes=json.array(), roads=json.array(),
        flipped=json.array(), warnings=json.array()}
    local cells, roads = {}, {}
    for _, id in ipairs(util.keys(graph.hexes)) do
        local h = {id=id, capital=graph.hexes[id].capital or false}
        cells[id] = h
        table.insert(result.hexes, h)
    end
    local objects = getObjects()
    table.sort(objects, function(a, b) return a.getGUID() < b.getGUID() end)
    for _, obj in ipairs(objects) do
        local p = map.positionToLocal(obj.getPosition())
        if p.y >= -0.2 and p.y <= data.tolerance.height then
            local piece = board.piece(obj)
            if piece then
                local group = piece.kind == "road" and "edge" or "hex"
                local id = board.nearest(graph.points[group], p, data.tolerance[group])
                local guid = obj.getGUID()
                if id then
                    local h = cells[id]
                    if (group == "edge" and roads[id]) or (h and h[piece.kind]) then
                        table.insert(result.warnings, id .. " · 겹침")
                    elseif group == "edge" then
                        roads[id] = guid
                    elseif piece.kind == "terrain" then
                        h.terrain, h.terrain_guid, h.reward = piece.id, guid, piece.reward
                        h.flipped = piece.back and obj.getStateId() == piece.back or
                            (not piece.back and obj.is_face_down == true)
                        if h.flipped then table.insert(result.flipped, id) end
                    else
                        h[piece.kind] = piece.id or true
                        h[piece.kind .. "_guid"] = guid
                    end
                end
            end
        end
    end
    for _, id in ipairs(util.keys(roads)) do
        table.insert(result.roads, {id=id, guid=roads[id]})
    end
    return result
end

function board.index(snapshot)
    local hexes, roads = {}, {}
    for _, h in ipairs(snapshot.hexes) do hexes[h.id] = h end
    for _, r in ipairs(snapshot.roads) do roads[r.id] = r.guid end
    return hexes, roads
end

state.register("board", function(viewer, warn)
    local result = {}
    for _, color in ipairs(util.keys(data.seats)) do
        local ok, snapshot = pcall(board.read, color)
        if ok then
            result[color] = snapshot
            for _, message in ipairs(snapshot.warnings) do warn(color .. " " .. message) end
        else warn(color .. " " .. tostring(snapshot)) end
    end
    return result
end)
function board.calculator(color)
    local result = {}
    local calc = data.calculator and getObjectFromGUID(data.calculator)
    if calc then
        for key, id in pairs(data.seats[color].calc_fields) do
            result[key] = tonumber(calc.UI.getValue(id))
        end
        local extra = SL_DATA.dump and SL_DATA.dump.calc_fields
        for key, id in pairs(extra and extra[color] or {}) do
            result[key] = tonumber(calc.UI.getValue(id))
        end
    end
    return result
end
if data.calculator then
    state.register("tts_score", function()
        local results = {}
        for color in pairs(data.seats) do results[color] = board.calculator(color) end
        return results
    end)
end
return board
