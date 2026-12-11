local stub = {}
local objects, specs = {}, {}
local messages, tasks = {}, {}
local frame, next_id = 0, 0
local fps = 60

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
    assert(not objects[guid], "duplicate object")
    local state = copy(spec)
    local position = state.position or {x = 0, y = 0, z = 0}
    local obj = {UI = ui()}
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
    function obj.call(name, params) return assert(obj[name], "unknown object method")(params) end
    objects[guid], specs[guid] = obj, state
    return obj
end

function stub.snapshot()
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

local global_object = {UI = ui()}
function global_object.call(name, params) return assert(_G[name], "unknown global")(params) end
local players = setmetatable({}, {__index = function(t, color)
    local player = {color = color, seated = false}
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
    Global = global_object, Player = players, UI = global_object.UI, Wait = wait,
    broadcastToAll = capture("broadcastToAll"), printToAll = capture("printToAll"),
    print = capture("print")
}
stub.messages = messages
return stub
