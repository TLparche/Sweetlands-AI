local config = SL_DATA.discard
local minimum, maximum = config.min, config.max

local function in_pile(obj)
    if obj.type ~= "Deck" and obj.type ~= "Card" then return false end
    if obj.held_by_color and obj.held_by_color ~= "" then return false end
    local p = obj.getPosition()
    return p.x >= minimum.x and p.x <= maximum.x and p.y >= minimum.y and
        p.y <= maximum.y and p.z >= minimum.z and p.z <= maximum.z
end

local function inspect()
    local pile, ids, count, settled = {}, {}, 0, true
    for _, obj in ipairs(getObjects()) do
        if in_pile(obj) then
            pile[#pile+1] = obj
            local n = obj.type == "Deck" and obj.getQuantity() or 1
            count = count + n
            ids[#ids+1] = obj.getGUID() .. "/" .. n
            settled = settled and obj.resting
        end
    end
    table.sort(ids)
    return count, table.concat(ids, ","), settled, pile
end

local function orient()
    local down = SL_DATA.discard_face ~= "up"
    local _, _, _, pile = inspect()
    for _, obj in ipairs(pile) do
        if in_pile(obj) and obj.is_face_down ~= down then obj.flip() end
    end
end

local waiting
for event, amount in pairs(config.events) do
    local before = {}
    SL.on_hook(event, "pre", function(p)
        before[p.guid] = inspect()
    end)
    SL.on_hook(event, "post", function(p)
        local baseline = before[p.guid]
        before[p.guid] = nil
        if not (p.globals and p.globals[SL_DATA.capture] == true and baseline) then return end
        if waiting then Wait.stop(waiting) end
        local previous, stable = nil, 0
        local function settled()
            local n, ids, resting = inspect()
            if n >= baseline + amount and resting and ids == previous then stable = stable + 1
            else stable = 0 end
            previous = ids
            return stable >= 8
        end
        local function finish()
            waiting = nil
            orient()
        end
        waiting = Wait.condition(finish, settled, 5, finish)
    end)
end
