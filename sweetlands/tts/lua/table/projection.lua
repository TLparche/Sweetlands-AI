local data, engine = SL_DATA.table, SL_DATA.engine
local rules = engine.rules
local M = {}
local row_index = {}
for _, row in ipairs(engine.row_slots) do
    row_index[row[1]] = row_index[row[1]] or {}
    row_index[row[1]][row[2]] = row[3]+1
end

local function offset(p, x, y, z)
    return {p[1]+x, p[2]+y, p[3]+z}
end

local function native(out, key, guid, p, attrs)
    local item = attrs or {}
    item.guid, item.position = guid, p
    out[key] = item
end

local function board_pieces(out, seat, s)
    local labs, rabbits = {}, 0
    local selectable = {}
    for _, line in ipairs(rules.personal_boards[s.boards[1]+1].rows) do
        local slots = {}
        for _, slot in ipairs(line.slots) do
            if not s.row_taken[row_index[line.building][slot.id]] then
                slots[slot.id] = true
                if line.pick ~= "any" then break end
            end
        end
        selectable[line.building] = slots
    end
    for _, row in ipairs(engine.row_slots) do
        local kind, slot, used = row[1], row[2], s.row_taken[row[3]+1]
        local drag = selectable[kind] and selectable[kind][slot] and ("row@"..kind.."@"..slot) or nil
        if kind == data.lab_id then
            for i, name in ipairs(data.lab_slots) do
                if name == slot then
                    if used then labs[#labs+1] = seat.labs[i]
                    else native(out, "lab@"..seat.labs[i], seat.labs[i], seat.lab_points[i], {drag=drag}) end
                end
            end
        elseif not used and seat.rows[kind] and seat.rows[kind][slot] then
            out["row@"..kind.."@"..slot] = {bag=seat.supplies[kind], position=seat.rows[kind][slot], drag=drag}
        end
    end
    for i, id in ipairs(engine.cells) do
        local p = seat.anchors[id]
        if s.terrain[i] >= 0 and s.face[i] >= 0 then
            local kind = rules.terrain_types[s.terrain[i]+1].id
            out["terrain@"..id] = {bag=seat.supplies[kind], template=data.terrain_faces[tostring(s.face[i])],
                position=p, yaw=p[4], state=s.flipped[i] and 2 or 1}
        end
        local b = rules.buildings[s.buildings[i]+1]
        if b then
            local place = offset(p, 0, 0.24, 0)
            if b.id == data.lab_id then
                local guid = assert(table.remove(labs, 1))
                native(out, "lab@"..guid, guid, place)
            else out["building@"..id] = {bag=seat.supplies[b.id], position=place} end
        end
        if s.rabbits[i] then
            rabbits = rabbits + 1
            local guid = seat.rabbits[rabbits]
            native(out, "rabbit@"..guid, guid, offset(p, 0.28, 0.26, 0))
        end
    end
    for i = rabbits+1, #seat.rabbits do
        local guid = seat.rabbits[i]
        native(out, "rabbit@"..guid, guid, data.homes[guid].position, {drag=i==rabbits+1 and "rabbit" or nil})
    end
    for i, occupied in ipairs(s.roads) do
        if occupied then
            local id = engine.edges[i]
            local p = seat.anchors[id]
            out["road@"..id] = {bag=seat.supplies.road, position=p, yaw=p[4]}
        end
    end
end

local function counters(out, seat, s)
    local function value(field, n)
        local guid = seat.counters[field]
        if guid then native(out, "counter@"..guid, guid, nil, {value=n}) end
    end
    for i, r in ipairs(rules.resources) do
        value(r.id, s.resources[i])
        value("income."..r.id, s.income[i])
    end
    value(data.diamond, s.diamonds[1])
    local heights = {}
    for i, r in ipairs(rules.score_kinds) do
        local suffix = data.points[r.id]
        if suffix then
            local guid, n = seat.counters["points."..suffix], s.points[i]
            local limit = #data.score_track-1
            local step = n <= 0 and 0 or 1+(n-1)%limit
            local h = heights[step] or 0
            native(out, "counter@"..guid, guid, offset(data.score_track[step+1],0,h,0), {value=n})
            heights[step] = h+0.10
        end
    end
    for i, track in ipairs(rules.tracks) do
        local lane, level = seat.tracks[track.id], s.tracks[i]
        if lane then
            local key = tostring(level)
            native(out, "track@"..track.id, lane.guid, lane.points[key], {note=lane.notes and lane.notes[key], drag="track@"..track.id})
        elseif track.id == seat.rail_id then
            for j, n in ipairs({level, s.second[i]}) do
                local places = seat.rail[tostring(n)]
                native(out, "train@"..j, seat.trains[j], places[math.min(j,#places)], {drag=n>=0 and ("train@"..j) or nil})
            end
        end
    end
end

local function cards(out, seat, s, color, journal)
    local columns, totals, tableau, pile = {}, {}, 0, 0
    for i, group in ipairs(data.columns) do columns[group], totals[group] = seat.columns[i], 0 end
    local order = {}
    for i in ipairs(rules.cards) do order[i] = i end
    table.sort(order,function(a,b)
        local x,y = journal.order[rules.cards[a].id] or 0,journal.order[rules.cards[b].id] or 0
        return x<y or x==y and a<b
    end)
    local f = s.stack[#s.stack]
    local install = f and f.params[1]=="install" and f.params[2]+1
    for _, i in ipairs(order) do
        local card = rules.cards[i]
        local key, guid = "card@"..card.id, data.cards[card.id]
        if s.hand[i] > 0 then native(out, key, guid, nil, {hand=color,drag=key})
        elseif s.discard_pile[i] > 0 then
            pile = pile + 1
            native(out, key, guid, offset(data.discard, 0, pile*0.025, 0))
        elseif s.tableau[i] > 0 then
            local group = engine.groups[s.installed[i]+1]
            local p
            if group then
                totals[group] = totals[group] + 1
                local depth = totals[group]-1
                p = offset(columns[group], 0, -depth*0.004, -depth*data.strip)
            else
                tableau = tableau + 1
                local stack = math.floor((tableau-1)/data.fan_count)
                local layer = (tableau-1)%data.fan_count
                p = offset(seat.used[1+stack], 0, layer*0.035, layer*data.strip)
            end
            native(out, key, guid, p, {drag=i==install and key or nil})
        elseif card.enabled and s.draw_pile[i] == 0 then
            native(out, key, guid, seat.used[1])
        end
    end
end

local function public_board(out, seat, s, reveals)
    local index, pending = 0, {}
    for _, frame in ipairs(s.stack) do
        if frame.kind=="OCCUPY" then pending[frame.params[1]+1]=true end
    end
    for _, space in ipairs(rules.spaces) do
        for _, slot in ipairs(space.slots) do
            index = index+1
            local n = s.occupancy[index]
            if n ~= -1 or pending[index] then
                local name = pending[index] and "pending@" or "disc@"
                out[name..space.id.."@"..slot.id] = {bag=data.disc_bag,
                    position=data.slots[space.id][slot.id], tint=n == -2 and "Black" or "White"}
            end
        end
    end
    for guid, tile in pairs(data.panels) do
        local round = rules.spaces[engine.index.spaces[tile.space]+1].opens_round
        native(out, "panel@"..guid, guid, nil, {state=s.round >= round and tile.open or 1})
    end
    local p = data.homes[data.round_marker].position
    native(out, "round", data.round_marker, {data.round_x[s.round], p[2], p[3]})
    for i, n in ipairs(s.support_board) do
        local tile = rules.support_tiles[n+1].id
        native(out, "support@"..tile, data.support_tiles[tile], data.support_positions[i])
    end
    native(out, "token", seat.token, seat.support[s.tokens[1]+1] or data.homes[seat.token].position, {drag="token"})
    native(out, "opponent", data.opponent, seat.support[s.tokens[2]+1] or data.opponent_home)
    for i, tile in ipairs(rules.tech_tiles) do
        local guid = data.tech_tiles[tile.id]
        local owned = s.tech_tiles[i] > 0
        local pos = owned and offset(seat.columns[1], -3.2, 0.06, (i-1)%6*1.15) or data.homes[guid].position
        if owned and i > 6 then pos = offset(pos, -2.6, 0, 0) end
        native(out, "tech@"..tile.id, guid, pos, {down=s.flips_used[i], drag=owned and not s.flips_used[i] and ("tech@"..tile.id) or nil})
    end
    for id, deck in pairs(data.decks) do
        native(out, "deck@"..id, deck.guid, deck.position, {down=true})
        for i, card in ipairs(reveals[id] or {}) do
            native(out, "reveal@"..card, deck.cards[card], offset(deck.reveal, 0, i*0.045, (i-1)*0.28))
        end
    end
    for i = 1,s.discs[1] do
        out["reserve@"..i] = {bag=data.disc_bag, position=offset(seat.columns[#seat.columns],2,0.18,-i*0.45),drag="reserve"}
    end
end

function M.scene(color, state, journal)
    local out, seat = {}, data.seats[color]
    local character = rules.characters[state.characters[1]+1].id
    native(out, "character", seat.character, nil, {state=seat.characters[character].state})
    native(out, "estate", seat.map, nil, {state=1})
    board_pieces(out, seat, state)
    counters(out, seat, state)
    cards(out, seat, state, color, journal)
    public_board(out, seat, state, journal.reveals)
    for face, guid in pairs(data.terrain_faces) do
        native(out, "face@"..face, guid, data.homes[guid].position, {drag="face@"..face})
    end
    return out
end

return M
