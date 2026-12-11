local state = sl_require("shell.state")
local basic = sl_require("shell.state_basic")
local actions = sl_require("shell.actions")
local json = sl_require("core.json")
local util = sl_require("core.util")
local cfg = SL_DATA.dump
local data = SL_DATA.board
local physical = data and sl_require("shell.board")
local passing = data and sl_require("shell.passing")
local round = SL_DATA.round_tools
local tracks = round and sl_require("shell.tracks")

local function seats()
    local colors = json.array()
    for _, player in ipairs(Player.getPlayers()) do
        if SL_DATA.roles.counters[player.color] then table.insert(colors, player.color) end
    end
    table.sort(colors)
    return colors
end

local function passed(color, r)
    if not color or not r then return end
    if passing and (passing.save()[color] or {})[tostring(r)] then return true end
    local markers = SL_DATA.roles["marker.turn." .. color:lower()] or {}
    for _, guid in ipairs(SL_DATA.roles["zone.turn.next"] or {}) do
        local zone = getObjectFromGUID(guid)
        if zone and zone.getObjects then
            for _, obj in ipairs(zone.getObjects(true)) do
                if obj.getGUID() == markers[1] then return true end
            end
        end
    end
    return false
end

local function token_column(panel, marker, snaps)
    if not marker then return end
    local p = panel.positionToLocal(marker.getPosition())
    if math.abs(p.y) <= data.tolerance.height then
        for index, snap in ipairs(cfg.support_snaps or {}) do
            local center = snaps[snap].position
            if (center.x-p.x)^2+(center.z-p.z)^2 <= data.support_lane^2 then return index-1 end
        end
    end
    return -1
end

local function clock()
    local r = actions.round()
    if state.phase or not r then return r, state.phase end
    local color = seats()[1]
    if passed(color, r) then return r, "pass" end
    local income = SL.round and SL.round.save().income
    local record = income and (income[color] or {})[tostring(r)]
    if record then
        if record.waiting or record.step < #record.plan then return r, "income" end
        return r, "action"
    end
    for _, row in ipairs(SL.ledger.tail()) do
        if row.round == r and row.color == color and row.kind == "action" then return r, "action" end
    end
    if cfg.setup_flag and _G[cfg.setup_flag] and color and data and cfg.support_snaps then
        local panel = getObjectFromGUID(data.support_board)
        local token = getObjectFromGUID(data.seats[color].support_marker)
        local column = panel and token_column(panel, token, panel.getSnapPoints())
        if column == -1 and r == 1 then return r, "setup" end
        if column and column >= 0 then return r, "income" end
    end
    return r, nil
end

state.clock = clock
state.register("seated", seats)
state.register("bindings", function()
    return {points=SL_DATA.score_counters, diamond=SL_DATA.diamond, calculator=cfg.calculator,
        faces=cfg.faces, capitals=cfg.capitals, native_draw=round and round.native_draw}
end)

local function card_list(objects, warn)
    local result, count, complete = json.array(), 0, true
    local function add(native, guid)
        local id = cfg.card_ids[tostring(native)] or cfg.card_guids[guid]
        count = count + 1
        if id then table.insert(result, id) else complete = false end
    end
    for _, obj in ipairs(objects) do
        if obj.type == "Card" then
            local record = obj.getData and obj.getData() or {}
            add(record.CardID, obj.getGUID())
        elseif obj.type == "Deck" then
            local by_guid
            for _, desc in ipairs(obj.getObjects()) do
                local native = desc.cardid or desc.CardID
                if not native and not cfg.card_guids[desc.guid] and obj.getData then
                    if not by_guid then
                        by_guid = {}
                        for _, card in ipairs(obj.getData().ContainedObjects or {}) do by_guid[card.GUID] = card.CardID end
                    end
                    native = by_guid[desc.guid]
                end
                add(native, desc.guid)
            end
        end
    end
    if not complete then warn("unmapped card") end
    return result, count, complete
end

function basic.read_cards(rows, viewer, warn)
    if not viewer then return end
    for color, row in pairs(rows) do
        if color:lower() == viewer:lower() and Player[color].getHandObjects then
            local objects = {}
            local zones = Player[color].getHandCount and Player[color].getHandCount() or 1
            local seen = {}
            for i = 1, zones do
                for _, obj in ipairs(Player[color].getHandObjects(i)) do
                    local guid = obj.getGUID()
                    if not seen[guid] then table.insert(objects, obj); seen[guid] = true end
                end
            end
            local ids, count, complete = card_list(objects, warn)
            row.hand = {count=count, card_ids=complete and ids or json.null}
        end
    end
end

local function scan_rows(color, seat, mat, objects)
    local rows = {}
    local reserves = {}
    for _, obj in ipairs(objects) do
        local piece = physical.piece(obj)
        if piece and piece.kind == "building" then
            reserves[piece.id] = reserves[piece.id] or {}
            table.insert(reserves[piece.id], obj)
        end
    end
    local function read(kind, panel, slots)
        local used = json.array()
        for id, point in pairs(slots) do
            local found = false
            for _, obj in ipairs(reserves[kind] or {}) do
                local p = panel.positionToLocal(obj.getPosition())
                if math.abs(p.y) <= data.tolerance.height and
                    (point.x-p.x)^2 + (point.z-p.z)^2 <= cfg.row_radius^2 then found = true; break end
            end
            if not found then table.insert(used, id) end
        end
        table.sort(used)
        rows[kind] = used
    end
    if mat and cfg.row_snaps then
        local snaps = mat.getSnapPoints()
        for kind, indices in pairs(cfg.row_snaps) do
            local points = {}
            for id, i in pairs(indices) do points[id] = assert(snaps[i], "missing row snap").position end
            read(kind, mat, points)
        end
    end
    local panel = getObjectFromGUID(seat.personal)
    if panel and cfg.lab_slots then
        local points = {}
        for _, p in ipairs(seat.labs) do points[cfg.lab_slots[p.position+1]] = p end
        read(data.lab_id, panel, points)
    end
    return rows
end

local function position(color, warn)
    local result = {tracks={}}
    for guid, marker in pairs(round and round.map.markers or {}) do
        if marker.color == color then
            local obj = getObjectFromGUID(guid)
            result.tracks[marker.track] = obj and tracks.position(marker, obj)
            if result.tracks[marker.track] == nil then warn(color .. " " .. marker.track .. " snap") end
        end
    end
    local seat = data and data.seats[color]
    if not seat then return result end
    local mat, board_id
    for guid, ids in pairs(round and round.characters[color] or {}) do
        local obj = getObjectFromGUID(guid)
        if obj then mat, board_id = obj, ids[2]; result.character_id = ids[1]; break end
    end
    local panel = getObjectFromGUID(seat.personal)
    if cfg.trains and panel then
        local levels = json.array()
        for _, guid in ipairs(cfg.trains[color]) do
            local level, p = passing.track_position(getObjectFromGUID(guid), panel, seat.rail, data.rail_tolerance)
            if not level and p and (p.x-data.rail_reserve[1])^2+(p.z-data.rail_reserve[2])^2 <= data.rail_reserve_tolerance^2 then level = -1 end
            table.insert(levels, level or json.null)
        end
        result.industry = levels
    end
    local zone = getObjectFromGUID(seat.character_zone)
    if zone and zone.getObjects then
        local objects = zone.getObjects(true)
        local ids, _, complete = card_list(objects, warn)
        if complete then table.sort(ids); result.tableau = ids end
        result.tech_tiles = json.array()
        for _, obj in ipairs(objects) do
            local id = data.tech[obj.getGUID()]
            if id then
                table.insert(result.tech_tiles, {id=id, flipped=obj.is_face_down == true})
            end
        end
        result.rows = scan_rows(color, seat, mat, objects)
        if board_id and cfg.modifiers then
            result.unlocks = {}
            for kind, slots in pairs(result.rows) do
                local rewards = cfg.modifiers[board_id][kind] or {}
                for _, slot in ipairs(slots) do
                    for target, delta in pairs(rewards[slot] or {}) do
                        result.unlocks[target] = (result.unlocks[target] or 0) + delta
                    end
                end
            end
        end
    end
    result.installed = {}
    for i, guid in ipairs(seat.columns) do
        local column = getObjectFromGUID(guid)
        local group = cfg.columns and cfg.columns[i]
        if group and column and column.getObjects then
            local objects = column.getObjects(true)
            table.sort(objects, function(a,b)
                local az,bz = a.getPosition().z,b.getPosition().z
                if az == bz then return a.getGUID() < b.getGUID() end
                return az > bz
            end)
            local cards, _, complete = card_list(objects, warn)
            if complete then result.installed[group] = cards end
        end
    end
    if passing and actions.round() then
        result.passed = passed(color, actions.round())
    end
    return result
end

local function by_seat(reader, warn)
    local result = {}
    for _, color in ipairs(seats()) do
        local ok, row = pcall(reader, color, warn)
        if ok then result[color] = row else warn(color .. " " .. tostring(row)) end
    end
    return result
end
state.register("position", function(_, warn) return by_seat(position, warn) end)
if not data then return end

state.register("pass_score", function(_, warn)
    return by_seat(function(color)
        local record = passing.preview(color)
        for _, row in ipairs(record.rows) do row.label = nil end
        return record
    end, warn)
end)

state.register("support", function(_, warn)
    local panel = assert(getObjectFromGUID(data.support_board), "missing support board")
    local snaps = panel.getSnapPoints()
    local tiles, tokens = json.array(), {}
    for _, snap in ipairs(cfg.support_snaps or {}) do
        local center = snaps[snap].position
        local found = {}
        for guid, id in pairs(data.support) do
            local obj = getObjectFromGUID(guid)
            if obj then
                local p = panel.positionToLocal(obj.getPosition())
                if math.abs(p.x-center.x) <= data.support_lane and math.abs(p.z) <= data.support_extent and math.abs(p.y) <= data.tolerance.height then
                    table.insert(found, {id=id,z=p.z})
                end
            end
        end
        table.sort(found, function(a,b) return a.z < b.z end)
        local column = json.array()
        for _, tile in ipairs(found) do table.insert(column, tile.id) end
        table.insert(tiles, column)
    end
    for color, seat in pairs(data.seats) do
        tokens[color] = token_column(panel, getObjectFromGUID(seat.support_marker), snaps)
    end
    if #tiles == 0 then warn("missing support bindings") end
    return {tiles=tiles, tokens=tokens}
end)

state.register("spaces", function(_, warn)
    local spaces, tokens = {}, {}
    if not cfg.disc_tag then warn("missing action token binding"); return json.array() end
    for _, obj in ipairs(getObjects()) do
        if obj.hasTag(cfg.disc_tag) then table.insert(tokens, obj) end
    end
    for guid, bindings in pairs(cfg.actions) do
        local panel = getObjectFromGUID(guid)
        for _, button in ipairs(panel and panel.getButtons and panel.getButtons() or {}) do
            local pair = bindings[button.click_function]
            if pair then
                local id, slot = pair[1], pair[2]
                spaces[id] = spaces[id] or {}
                spaces[id][slot] = json.null
                for _, token in ipairs(tokens) do
                    local p = panel.positionToLocal(token.getPosition())
                    local center = button.position
                    if math.abs(p.y) <= data.tolerance.height and ((center.x or center[1])-p.x)^2+((center.z or center[3])-p.z)^2 <= cfg.action_radius^2 then
                        spaces[id][slot] = "occupied"; break
                    end
                end
            end
        end
    end
    local result = json.array()
    for _, id in ipairs(util.keys(spaces)) do table.insert(result, {id=id,slots=spaces[id]}) end
    return result
end)

