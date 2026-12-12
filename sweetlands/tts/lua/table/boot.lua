local api = sl_require("engine")
local json = sl_require("core.json")
local hud = sl_require("table.hud")
local render = sl_require("table.render")
local chain = sl_require("core.chain")
local intent = sl_require("table.intent")
local data = SL_DATA.engine
local s
local function empty()
    local seats = {}
    for color in pairs(SL_DATA.table.seats) do seats[color] = {page=1,options={},auto=true} end
    return {seats=seats, keys=json.array(), marks=json.array(), history={}, auto=true, page_size=6}
end
local function draw(offered)
    local session = s
    s.busy = true
    intent.clear()
    render.draw(s.color,s.game.s,hud.journal(s.keys),function()
        if s == session then s.busy = false hud.refresh(s) end
    end,offered)
end

local function record(key)
    s.history[#s.marks+1] = api.snapshot(s.game)
    s.marks[#s.marks+1] = #s.keys
    local ok, err = pcall(api.apply,s.game,key)
    if not ok then
        s.history[#s.marks] = nil
        table.remove(s.marks)
        SL.log.warn(err)
        printToColor("지금은 이 선택을 적용할 수 없습니다", s.color)
        return false
    end
    s.keys[#s.keys+1] = key
    return true
end

local function settle(grouped,offered)
    while api.actor(s.game) ~= nil do
        if api.actor(s.game) == "chance" then
            s.keys[#s.keys+1] = api.resolve_chance(s.game)
        else
            local v = api.view(s.game,0)
            if not s.auto or #v.options ~= 1 or v.options[1]=="stop" or intent.physical(v.options[1]) then break end
            if grouped then
                local ok = pcall(api.apply,s.game,v.options[1])
                if not ok then break end
                s.keys[#s.keys+1] = v.options[1]
            else
                if not record(v.options[1]) then break end
                grouped = true
            end
        end
    end
    s.seats[s.color].page = 1
    draw(offered)
end

local function undo()
    local count = #s.marks
    if count == 0 then return end
    local target = s.marks[count]
    if s.history[count] then s.game = api.restore(data,s.history[count])
    else
        local g = api.new(data,{character=s.seats[s.color].character},s.seed)
        for i = 1,target do
            if api.actor(g) == "chance" then assert(api.resolve_chance(g) == s.keys[i], "invalid chance log")
            else api.apply(g,s.keys[i]) end
        end
        s.game = g
    end
    s.history[count] = nil
    table.remove(s.marks)
    while #s.keys > target do table.remove(s.keys) end
    s.seats[s.color].page = 1
    draw()
end

function SL_table_click(player, _, id)
    if not s or s.busy then return end
    local cmd, key, seat = hud.control(s,player,id)
    if cmd == "pick" and key then
        if s.game then
            if record(key) then settle(true) end
            return
        elseif key == SL_DATA.table.side then seat.side = key
        else seat.character = key end
    elseif cmd == "start" and not s.game and seat.character and seat.side then
        s.color = player.color
        render.supplies(s.color)
        s.auto = seat.auto
        s.seed = math.random(1, 1000000000)
        s.game = api.new(data,{character=seat.character},s.seed)
        settle()
        return
    elseif cmd == "undo" and s.game then undo() return
    elseif cmd=="all" or cmd=="free" then
        seat.mode = seat.mode~=cmd and cmd or nil
        seat.page = 1
    elseif cmd == "prev" then seat.page = seat.page-1
    elseif cmd == "next" then seat.page = seat.page+1
    elseif cmd == "auto" then
        if s.game then
            s.auto = not s.auto
            if s.auto then settle() return end
        else seat.auto = not seat.auto end
    else return end
    hud.refresh(s)
end

local function physical(keys,offered)
    if not keys then return end
    if not record(keys[1]) then
        if offered and offered.stock then offered.obj.destruct() end
        draw()
        return
    end
    for i=2,#keys do
        local ok
        if api.actor(s.game)=="chance" then
            local ran, key = pcall(api.resolve_chance,s.game)
            ok = ran and key==keys[i]
        else ok = pcall(api.apply,s.game,keys[i]) end
        if not ok then
            if offered and offered.stock then offered.obj.destruct() end
            undo()
            return
        end
        s.keys[#s.keys+1] = keys[i]
    end
    settle(true,offered)
end

chain("onObjectLeaveContainer", function(bag,obj) intent.extracted(s,bag,obj) end)
chain("onObjectPickUp", function(color,obj) intent.pickup(s,color,obj) end)
chain("onObjectDrop", function(color,obj) physical(intent.drop(s,color,obj)) end)
chain("tryObjectRotate", function(obj,_,flip,color,_,old) return intent.allow_rotation(s,color,obj,flip,old) end)
chain("onObjectRotate", function(obj,_,flip,color,_,old) physical(intent.rotate(s,color,obj,flip,old)) end)
chain("tryObjectEnterContainer", function(_,obj) return intent.allow_container(obj) end)

function SL_table_hover(player, _, id) hud.hover(s, player, id) end
function SL_table_leave(_, _, id) render.leave(id) end

chain("onSave", function()
    if not s or not s.game then return "" end
    render.leave()
    render.destinations()
    return json.encode({version=1, color=s.color, seed=s.seed, character=s.seats[s.color].character,
        auto=s.auto, mode=s.seats[s.color].mode, keys=s.keys, marks=s.marks, snapshot=api.snapshot(s.game)})
end)

chain("onLoad", function(saved)
    s = empty()
    local session = s
    if saved and saved ~= "" then
        local record = json.decode(saved)
        assert(record.version == 1,"unknown table save")
        s.color, s.seed, s.auto = record.color, record.seed, record.auto
        s.seats[s.color].character = record.character
        s.seats[s.color].mode = record.mode
        s.keys, s.marks = record.keys, record.marks
        s.game = api.restore(data, record.snapshot)
    end
    s.busy = true
    Wait.frames(function()
        if session ~= s then return end
        render.reset()
        render.supplies(s.color)
        if s.game then draw() else s.busy = false hud.refresh(s) end
    end,2)
end)
