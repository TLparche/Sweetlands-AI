local util = sl_require("core.util")
local projection = sl_require("table.projection")
local data = SL_DATA.table
local M = {}
local known, previous, dirty = {}, {}, {}
local prefix = "SLT/"
local hover_object, hover_lines, hover_id
local drag_lines
local bag_calls = {}

function M.destinations(targets)
    if drag_lines then Global.setVectorLines(drag_lines) drag_lines = nil end
    if not targets or #targets == 0 then return end
    M.leave()
    drag_lines = Global.getVectorLines() or {}
    local lines = {}
    for _, line in ipairs(drag_lines) do lines[#lines+1] = line end
    for _, target in ipairs(targets) do
        local p, ring = target.position, {}
        for i=0,12 do
            local a = i*math.pi/6
            ring[#ring+1] = {p[1]+math.cos(a)*target.radius*0.65,p[2]+0.16,p[3]+math.sin(a)*target.radius*0.65}
        end
        lines[#lines+1] = {points=ring, color={0.2,0.9,0.55}, thickness=0.06}
    end
    Global.setVectorLines(lines)
end

function M.leave(id)
    if not hover_object or id and hover_id ~= id then return end
    if hover_lines then hover_object.setVectorLines(hover_lines)
    else hover_object.highlightOff() end
    hover_object, hover_lines, hover_id = nil,nil,nil
end

local function managed(memo)
    if type(memo) == "string" and string.sub(memo,1,#prefix) == prefix then
        return string.sub(memo,#prefix+1)
    end
end

function M.reset()
    known, previous, dirty = {}, {}, {}
    for _, obj in ipairs(getObjects()) do
        local key = managed(obj.memo)
        if key then known[key] = obj.getGUID() end
        if (obj.memo or ""):match("^SLT%-pull/") then obj.destruct()
        elseif obj.type == "Deck" then
            for _, entry in ipairs(obj.getObjects()) do
                key = managed(entry.memo)
                if key then known[key] = entry.guid end
            end
        end
    end
end

local function container(guid)
    local parent = data.parents[guid]
    local bag = parent and getObjectFromGUID(parent)
    if bag then
        for _, child in ipairs(bag.getObjects()) do
            if child.guid == guid then return bag end
        end
    end
    for _, deck in ipairs(getObjects()) do
        if deck.type == "Deck" then
            for _, child in ipairs(deck.getObjects()) do if child.guid == guid then return deck end end
        end
    end
end

local function equal(a, b)
    if not a then return false end
    for k, v in pairs(a) do
        if k == "position" then
            local p = b.position
            if not p or p[1]~=v[1] or p[2]~=v[2] or p[3]~=v[3] then return false end
        elseif b[k] ~= v then return false end
    end
    for k in pairs(b) do if a[k] == nil then return false end end
    return true
end

local function fetch(key, item)
    local guid = known[key] or item.guid
    local obj = guid and getObjectFromGUID(guid)
    if obj then return obj end
    local p = item.position
    local at = p and {p[1],p[2]+0.1,p[3]} or nil
    if item.template then return assert(getObjectFromGUID(item.template)).clone({position=at}) end
    local bag = item.bag and getObjectFromGUID(item.bag) or guid and container(guid)
    if bag then
        local params = {position=at,smooth=false}
        if not item.bag then params.guid = guid end
        bag_calls[bag.getGUID()] = true
        local ok, result = pcall(bag.takeObject,params)
        bag_calls[bag.getGUID()] = nil
        if not ok then error(result) end
        return result
    end
    error("물리 객체 확인 필요 "..key)
end

local function finish_place(obj, key, item)
    obj.memo = prefix..key
    known[key] = obj.getGUID()
    obj.highlightOff()
    obj.setLock(not item.drag)
    if item.value ~= nil then obj.call("SL_display", item.value) end
    if item.note then obj.setGMNotes(item.note) end
    if item.tint then obj.setColorTint(item.tint == "Black" and {0.15,0.15,0.15} or {1,1,1}) end
    if item.hand then
        if obj.is_face_down then obj.setRotation({0,obj.getRotation().y,0}) end
        for _, card in ipairs(Player[item.hand].getHandObjects()) do
            if card.getGUID() == obj.getGUID() then return end
        end
        obj.setLock(false)
        obj.deal(1,item.hand)
    elseif item.position then
        local p = item.position
        obj.setPosition({p[1],p[2],p[3]})
        obj.setRotation({0,item.yaw or 180,item.down and 180 or 0})
    end
end

function M.source(obj)
    local key = managed(obj.memo)
    local item = key and previous[key]
    if item and known[key]==obj.getGUID() then return item.drag, key end
end

function M.return_to_scene(obj)
    local _, key = M.source(obj)
    if key then finish_place(obj,key,previous[key]) return true end
end

function M.moved(obj)
    local _, key = M.source(obj)
    if key then dirty[key] = true end
end

function M.taking(bag) return bag_calls[bag.getGUID()] end

function M.supplies(color)
    local active = color and data.seats[color].bags or {}
    for _, seat in pairs(data.seats) do
        for _, guid in pairs(seat.supplies) do
            local obj = getObjectFromGUID(guid)
            if obj then obj.interactable = active[guid] ~= nil end
        end
    end
    for _, guid in ipairs(data.inactive) do getObjectFromGUID(guid).interactable=false end
    for _, obj in ipairs(getObjects()) do
        for _, tag in ipairs(obj.getTags()) do
            local owner = tag:lower():gsub("^%l",string.upper)
            if data.seats[owner] then obj.interactable=owner==color end
        end
        if obj.type=="Deck" or obj.type=="Bag" or obj.type=="Infinite" then
            obj.interactable = active[obj.getGUID()]~=nil
        end
    end
    getObjectFromGUID(data.disc_bag).interactable = color ~= nil
end

local function when_ready(obj, fn)
    if obj.spawning then Wait.condition(fn,function() return not obj.spawning end)
    else fn() end
end

local function place(key, item, done)
    local obj = assert(fetch(key,item), "가져오기 실패 "..key)
    obj.memo = prefix..key
    when_ready(obj,function()
        if item.state and obj.getStateId() ~= item.state then
            obj = assert(obj.setState(item.state))
            obj.memo = prefix..key
        end
        when_ready(obj,function() finish_place(obj,key,item) done() end)
    end)
end

local function remove(key)
    local guid = known[key]
    local obj = getObjectFromGUID(guid)
    local parent = data.parents[guid]
    if parent then
        local dest = getObjectFromGUID(parent)
        local bag = not obj and container(guid)
        if bag and dest and bag.getGUID() == dest.getGUID() then known[key] = nil return end
        if bag then obj = bag.takeObject({guid=guid,smooth=false}) end
        if obj then
            obj.memo = ""
            obj.setLock(false)
            if dest then dest.putObject(obj)
            else
                local home = assert(data.homes[parent])
                obj.setRotation(home.rotation)
                obj.setPosition(home.position)
            end
        end
    elseif obj then obj.destruct() end
    known[key] = nil
end

local function adopt(scene, offered)
    for _, key in ipairs(util.keys(known)) do
        local guid = known[key]
        local suffix = key:match("^pending@(.+)$")
        if suffix and scene["disc@"..suffix] and not scene[key] then
            known[key],previous[key] = nil,nil
            known["disc@"..suffix] = guid
        end
    end
    if not offered then return end
    local obj, key = offered.obj, offered.dest
    if key and not scene[key] then key=key:gsub("^disc@","pending@") end
    local _, source = M.source(obj)
    if key and scene[key] and not scene[key].guid and not scene[key].template and
            (offered.stock or source and not scene[source]) then
        if source then known[source],previous[source],dirty[source] = nil,nil,nil end
        obj.memo = prefix..key
        known[key],dirty[key] = obj.getGUID(),true
    elseif offered.stock then obj.destruct() end
end

function M.draw(color, state, reveals, done, offered)
    M.leave()
    M.destinations()
    local scene = projection.scene(color, state, reveals)
    adopt(scene,offered)
    local queue = {}
    for _, key in ipairs(util.keys(known)) do
        if not scene[key] then queue[#queue+1] = key end
    end
    for _, key in ipairs(util.keys(scene)) do
        if dirty[key] or not equal(previous[key], scene[key]) then queue[#queue+1] = key end
    end
    local function step(i)
        local key = queue[i]
        if not key then done() return end
        local function next_item()
            previous[key], dirty[key] = scene[key], nil
            if i%6 == 0 then Wait.frames(function() step(i+1) end,2)
            else step(i+1) end
        end
        if scene[key] then place(key,scene[key],next_item)
        else remove(key) next_item() end
    end
    step(1)
end

function M.highlight(color, parts, id)
    M.leave()
    local seat = data.seats[color]
    for i = #parts, 2, -1 do
        local part = parts[i]
        if data.outlines[part] then
            hover_object, hover_id = getObjectFromGUID(seat.map), id
            hover_lines = hover_object.getVectorLines() or {}
            local lines = {}
            for _, line in ipairs(hover_lines) do lines[#lines+1] = line end
            lines[#lines+1] = {points=data.outlines[part],color={1,0.8,0.16},thickness=0.04}
            hover_object.setVectorLines(lines)
            return
        end
        if data.cards[part] then
            hover_object, hover_id = getObjectFromGUID(data.cards[part]) or container(data.cards[part]), id
            if hover_object then hover_object.highlightOn(color, 3) end
            return
        end
    end
end

return M
