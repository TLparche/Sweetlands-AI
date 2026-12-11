local actions = sl_require("shell.actions")
local counters = sl_require("shell.counters")
local effects = sl_require("core.effects")
local util = sl_require("core.util")
local chain = sl_require("core.chain")
local data = SL_DATA.round_tools
local tracks = {paid={}}

local function evaluate(list)
    return effects.evaluate({op="seq", effects=list}, SL_DATA)
end

function tracks.advance(color, id, position)
    local track = data.tracks[id]
    if not track or not SL_DATA.roles.counters[color] then return end
    local paid = tracks.paid[color] or {}
    local previous = paid[id] or 0
    if position <= previous then return end
    local final = track.levels[#track.levels]
    if not final or position > final.position then return end
    local cost
    if position == final.position and #track.cost > 0 then
        cost = evaluate(track.cost)
        if #cost.unsupported > 0 or #cost.choices > 0 or #cost.pending > 0 or cost.draws > 0 then
            actions.warn(color, "진입 비용 수동 확인 · " .. id)
            return
        end
        if not counters.can_apply(color, cost.deltas) then
            actions.warn(color, "진입 비용 부족 또는 카운터 확인 · " .. id)
            return
        end
    end
    for _, level in ipairs(track.levels) do
        if level.position > previous and level.position <= position then
            local result = evaluate(level.rewards)
            if cost and level.position == final.position then
                for k, delta in pairs(cost.deltas) do result.deltas[k] = (result.deltas[k] or 0)+delta end
            end
            if not actions.apply(color, result, "track", id .. "." .. level.position) then return end
            paid[id] = level.position
            tracks.paid[color] = paid
            actions.changed("track")
        end
    end
end

function tracks.undo(row)
    local paid = tracks.paid[row.color]
    local id = row.note:match("^(.+)%.%d+$")
    local level = paid and paid[id]
    if not level then return end
    local previous
    for _, l in ipairs(data.tracks[id].levels) do
        if l.position < level and l.position > 0 then previous = l.position end
    end
    paid[id] = previous
end

local function position(marker, obj)
    local map = data.map
    local board = getObjectFromGUID(marker.board or map.board)
    if not board then return end
    local p = board.positionToLocal(obj.getPosition())
    local nearest, distance = nil, map.radius * map.radius
    for i, snap in ipairs(board.getSnapPoints()) do
        local dx, dz = p.x-snap.position.x, p.z-snap.position.z
        local d = dx*dx + dz*dz
        if d < distance then nearest, distance = i, d end
    end
    return map.lanes[marker.track][tostring(nearest)]
end

tracks.position = position

function tracks.allocate(color, e)
    local levels = {}
    for guid, marker in pairs(data.map.markers or {}) do
        if marker.color == color then
            local obj = getObjectFromGUID(guid)
            if obj then levels[marker.track] = position(marker, obj) end
        end
    end
    local groups, totals = {}, {}
    local lowest = type(e.group) == "table" and e.group.lowest_total
    for _, id in ipairs(e.tracks) do
        local group = data.tracks[id] and data.tracks[id].group
        if not group or (lowest and not levels[id]) then return e.unresolved end
        if lowest or group == e.group then
            groups[group] = groups[group] or {}
            table.insert(groups[group], {op="track", track=id, steps=1})
            totals[group] = (totals[group] or 0) + (levels[id] or 0)
        end
    end
    local minimum = math.huge
    for _, total in pairs(totals) do minimum = math.min(minimum, total) end
    local options = {}
    for _, group in ipairs(util.keys(groups)) do
        if not lowest or totals[group] == minimum then
            local options_in_group = groups[group]
            local move = options_in_group[1]
            if #options_in_group > 1 then move = {op="choice", pick=1, options=options_in_group} end
            table.insert(options, {op="repeat", times=e.steps, effect=move, hud_label=group})
        end
    end
    if #options == 0 then return e.unresolved end
    if #options == 1 then return options[1] end
    return {op="choice", pick=1, options=options}
end

local settling = {}

local function cancel(guid)
    if settling[guid] then Wait.stop(settling[guid]); settling[guid] = nil end
end

chain("onObjectPickUp", function(_, obj) cancel(obj.getGUID()) end)
chain("onObjectDrop", function(_, obj)
    local map = data.map
    local guid = obj.getGUID()
    local marker = map.markers and map.markers[guid]
    if not marker then return end
    cancel(guid)
    local function settled()
        settling[guid] = nil
        local piece = getObjectFromGUID(guid)
        if not piece then return end
        local level = position(marker, piece)
        if level then tracks.advance(marker.color, marker.track, level)
        else actions.warn(marker.color, "트랙 스냅 위치를 확인하세요") end
    end
    settling[guid] = Wait.condition(settled, function()
        local piece = getObjectFromGUID(guid)
        return not piece or piece.resting
    end, 4, function()
        settling[guid] = nil
        actions.warn(marker.color, "마커가 멈춘 뒤 다시 놓아 주세요")
    end)
end)
return tracks
