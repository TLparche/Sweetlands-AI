local stub = {}
local objects, specs = {}, {}
local messages, tasks = {}, {}
local frame, next_id = 0, 0
local fps = 60
local serial = 0

local function fresh_guid()
    repeat serial = serial + 1 until not objects["stub"..serial]
    return "stub"..serial
end

local function vector(p)
    return {x=p.x or p[1], y=p.y or p[2], z=p.z or p[3]}
end

local function copy(value)
    if type(value) ~= "table" then return value end
    local result = {}
    for k, v in pairs(value) do result[k] = copy(v) end
    return result
end

local function ui()
    local attributes, values = {}, {}
    return {
        setAttribute = function(id, key, value)
            attributes[id] = attributes[id] or {}
            attributes[id][key] = value
        end,
        getAttribute = function(id, key)
            return attributes[id] and attributes[id][key]
        end,
        setValue = function(id, value) values[id] = value end,
        getValue = function(id) return values[id] end
    }
end

function stub.add_object(spec)
    local guid = assert(spec.guid)
    local restored = guid:match("^stub(%d+)")
    if restored then serial = math.max(serial,tonumber(restored)) end
    assert(not objects[guid], "duplicate object")
    local state = copy(spec)
    local position = state.position or {x = 0, y = 0, z = 0}
    position = vector(position)
    local obj = {UI = ui(), memo=state.memo or "", type=state.type, is_face_down=state.down or false}
    function obj.setPosition(p)
        position = vector(p)
        state.position, state.hand = position, nil
    end
    function obj.setRotation(p)
        state.rotation = vector(p)
        obj.is_face_down = state.rotation.z % 360 == 180
    end
    function obj.getRotation() return copy(state.rotation or {x=0,y=0,z=0}) end
    function obj.setLock(v) state.locked = v end
    function obj.getLock() return state.locked or false end
    function obj.getHighlight() return state.highlight end
    function obj.setColorTint(c) state.tint = c end
    function obj.highlightOn(c) state.highlight = c end
    function obj.highlightOff() state.highlight = nil end
    function obj.getVectorLines() return copy(state.lines or {}) end
    function obj.setVectorLines(lines) state.lines = copy(lines) end
    function obj.deal(_, color) state.hand = color end
    function obj.getStateId() return state.state_id or (state.states and 1 or -1) end
    function obj.setState(id)
        local ids = assert(state.states, "object has no states")
        local target = assert(ids[tostring(id)], "missing state")
        objects[guid], specs[guid] = nil, nil
        guid = target
        state.guid, state.state_id = guid, id
        objects[guid], specs[guid] = obj, state
        return obj
    end
    function obj.destruct() objects[guid], specs[guid] = nil, nil end
    function obj.clone(params)
        local child = copy(state)
        child.guid = fresh_guid()
        if child.states then
            for i in pairs(child.states) do child.states[i] = child.guid.."s"..i end
            child.states[tostring(child.state_id or 1)] = child.guid
        end
        child.position = params.position or position
        return stub.add_object(child)
    end
    function obj.getObjects()
        local entries = {}
        if state.zone_size then
            for k, other in pairs(objects) do
                local p = other.getPosition()
                if k ~= guid and math.abs(p.x-position.x) <= state.zone_size.x/2
                    and math.abs(p.z-position.z) <= state.zone_size.z/2
                    and math.abs(p.y-position.y) <= state.zone_size.y/2 then
                    entries[#entries+1] = other
                end
            end
        else
            for _, child in ipairs(state.contents or {}) do
                entries[#entries+1] = {guid=child.guid,memo=child.memo}
            end
        end
        return entries
    end
    function obj.takeObject(params)
        for i, child in ipairs(state.contents or {}) do
            if not params.guid or child.guid == params.guid then
                local piece = copy(child)
                if state.infinite then
                    piece.guid = fresh_guid()
                    if piece.states then
                        for k in pairs(piece.states) do piece.states[k] = piece.guid.."s"..k end
                        piece.states["1"] = piece.guid
                    end
                else table.remove(state.contents,i) end
                piece.position = params.position or position
                local result = stub.add_object(piece)
                if obj.type == "Deck" and #state.contents == 1 then
                    local last = table.remove(state.contents)
                    last.position = position
                    obj.destruct()
                    stub.add_object(last)
                end
                return result
            end
        end
        error("missing contained object")
    end
    function obj.putObject(other)
        local child = specs[other.getGUID()]
        child.memo = other.memo
        state.contents[#state.contents+1] = child
        other.destruct()
    end
    function obj.createButton(b)
        state.buttons = state.buttons or {}
        state.buttons[#state.buttons+1] = {label=b.label}
    end
    function obj.editButton(b) state.buttons[b.index+1].label = b.label end
    function obj.getButtons() return state.buttons end
    function obj.getGUID() return guid end
    function obj.getGMNotes() return state.notes or "" end
    function obj.setGMNotes(s) state.notes = tostring(s) end
    function obj.updateLabel(n) obj.setGMNotes(n) end
    function obj.getTags() return copy(state.tags or {}) end
    function obj.hasTag(tag)
        for _, t in ipairs(state.tags or {}) do
            if t == tag then return true end
        end
        return false
    end
    function obj.getPosition() return copy(position) end
    function obj.positionToLocal(p)
        return {x = p.x - position.x, y = p.y - position.y, z = p.z - position.z}
    end
    function obj.getSnapPoints() return copy(state.snap_points or {}) end
    local env = setmetatable({self=obj}, {__index=_G})
    if state.script then assert(load(state.script,"object","t",env))() end
    function obj.call(name, params) return assert(rawget(env,name) or obj[name], "unknown object method")(params) end
    objects[guid], specs[guid] = obj, state
    return obj
end

function stub.snapshot()
    for guid, obj in pairs(objects) do
        specs[guid].memo, specs[guid].down = obj.memo, obj.is_face_down
    end
    return copy(specs)
end

local function capture(channel)
    return function(...)
        local args = {}
        for i = 1, select("#", ...) do args[i] = tostring(select(i, ...)) end
        messages[#messages + 1] = {channel = channel, text = args[1] or "", args = args}
    end
end

local function schedule(task)
    next_id = next_id + 1
    tasks[next_id] = task
    return next_id
end

local wait = {}
function wait.frames(fn, n)
    return schedule({fn = fn, due = frame + math.max(1, n or 1)})
end

function wait.time(fn, seconds, repetitions)
    local interval = math.max(1, math.ceil(seconds * fps))
    return schedule({fn = fn, due = frame + interval, interval = interval, left = repetitions or 1})
end

function wait.condition(fn, predicate, timeout, expired)
    local deadline
    if timeout and timeout >= 0 then deadline = frame + math.ceil(timeout * fps) end
    return schedule({fn = fn, predicate = predicate, deadline = deadline, expired = expired})
end

function wait.stop(id) tasks[id] = nil end

function stub.advance(n)
    assert(n >= 0 and n == math.floor(n), "invalid frame count")
    for step = 1, n do
        frame = frame + 1
        for id = 1, next_id do
            local task = tasks[id]
            if task then
                local ready = task.due and frame >= task.due or task.predicate and task.predicate()
                if ready then
                    if task.left and (task.left == -1 or task.left > 1) then
                        if task.left > 1 then task.left = task.left - 1 end
                        task.due = frame + task.interval
                    else
                        tasks[id] = nil
                    end
                    task.fn()
                elseif task.deadline and frame >= task.deadline then
                    tasks[id] = nil
                    if task.expired then task.expired() end
                end
            end
        end
    end
end

function stub.pickup(color, obj)
    if obj.getLock() or obj.interactable==false then return false end
    obj.held_by_color = color
    onObjectPickUp(color,obj)
    return true
end

function stub.pull(color, bag)
    if bag.interactable==false then return end
    local obj = bag.takeObject({position=bag.getPosition()})
    onObjectLeaveContainer(bag,obj)
    stub.pickup(color,obj)
    return obj
end

function stub.drop(color, obj, position)
    if obj.held_by_color~=color then return false end
    obj.held_by_color = nil
    obj.setPosition(position)
    onObjectDrop(color,obj)
    return true
end

function stub.rotate(color, obj)
    if obj.getLock() then return false end
    local spin, old = obj.getRotation().y,obj.getRotation().z
    local flip = (old+180)%360
    if tryObjectRotate and not tryObjectRotate(obj,spin,flip,color,spin,old) then return false end
    obj.setRotation({0,spin,flip})
    onObjectRotate(obj,spin,flip,color,spin,old)
    return true
end

local global_lines = {}
local global_object = {UI = ui()}
function global_object.getVectorLines() return copy(global_lines) end
function global_object.setVectorLines(lines) global_lines = copy(lines) end
function global_object.call(name, params) return assert(_G[name], "unknown global")(params) end
local players = setmetatable({}, {__index = function(t, color)
    local player = {color = color, seated = false}
    for _, zone in pairs(specs) do
        if zone.hand_color == color then
            function player.getHandObjects()
                local hand = {}
                for guid, state in pairs(specs) do
                    if state.hand == color then hand[#hand+1] = objects[guid] end
                end
                return hand
            end
            break
        end
    end
    function player.pingTable(p) player.ping = vector(p) end
    rawset(t, color, player)
    return player
end})

function players.getPlayers()
    local seated = {}
    for _, player in pairs(players) do
        if type(player) == "table" and player.seated then seated[#seated + 1] = player end
    end
    table.sort(seated, function(a, b) return a.color < b.color end)
    return seated
end

stub.api = {
    getObjectFromGUID = function(guid) return objects[guid] end,
    getObjects = function()
        local result = {}
        for _, obj in pairs(objects) do result[#result+1] = obj end
        return result
    end,
    Global = global_object, Player = players, UI = global_object.UI, Wait = wait,
    broadcastToAll = capture("broadcastToAll"), printToAll = capture("printToAll"),
    print = capture("print"), printToColor = capture("printToColor")
}
stub.messages = messages
return stub
