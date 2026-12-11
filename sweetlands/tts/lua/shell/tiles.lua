local board = sl_require("shell.board")
local effects = sl_require("core.effects")
local actions = sl_require("shell.actions")
local tiles = {}
local paid, owing = {}, {}

function tiles.save() return {paid=paid, owing=owing} end
function tiles.restore(saved)
    paid, owing = saved.paid or {}, saved.owing or {}
end

local function grant(color, h)
    local guid = h.terrain_guid
    if not guid or paid[guid] or (h.flipped and not owing[guid]) then return end
    local obj = getObjectFromGUID(guid)
    if not obj then return end
    local piece = board.piece(obj)
    local reward = board.data.rewards[h.reward]
    local result = effects.evaluate(reward or {op="manual"}, SL_DATA)
    local ok, reason = SL.counters.can_apply(color, result.deltas)
    if not ok then actions.warn(color, tostring(reason)); return end
    local old = owing[guid] or guid
    if not h.flipped then
        if piece.back then
            obj = obj.setState(piece.back)
            if not obj then actions.warn(color, "타일 상태 확인 필요"); return end
        else obj.flip() end
        guid = obj.getGUID()
        owing[guid] = old
        for _, item in ipairs(actions.queue(color).items) do
            if item.seen and item.seen[old] then item.seen[guid] = true end
        end
    end
    local row = actions.apply(color, result, "tile", h.id)
    if row then
        paid[guid], paid[old], owing[guid] = true, true, nil
        actions.changed("tile")
    end
end

function tiles.drop(color, snapshot, kind, id)
    local graph = board.data.graphs[board.data.seats[color].map]
    local hexes, roads = board.index(snapshot)
    if #snapshot.warnings > 0 then return end
    if kind == "road" and roads[id] then
        for _, hex in ipairs(graph.edges[id].hexes) do grant(color, hexes[hex]) end
    elseif kind == "terrain" then
        for _, edge in ipairs(graph.hexes[id].edges) do
            if roads[edge] then grant(color, hexes[id]); break end
        end
    end
end
return tiles

