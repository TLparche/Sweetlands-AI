local api = sl_require("engine")
local render = sl_require("table.render")
local data, engine = SL_DATA.table, SL_DATA.engine
local M = {}
local actions = {}
for _, row in ipairs(engine.actions) do actions[row[1]] = row end
M.actions = actions

local function parts(key)
    local row = actions[key]
    local i = row[2]=="procedure" and 3 or 2
    return row[i],row[i+1],row[i+2]
end

local gestures = {space=true,disc=true,card=true,discard=true,support=true,terrain=true,
    road=true,build=true,target=true,track=true,flip=true,from_hand=true,mixed=true}
function M.physical(key)
    local kind = parts(key)
    return gestures[kind] or kind=="install"
end

local function fork(g)
    return api.restore(engine,api.snapshot(g))
end

local function legal_option(g, kind, value)
    for _, key in ipairs(api.legal(g)) do
        local k, a = parts(key)
        if k==kind and a==value then return key end
    end
end

local function options(g, seat, source, targets, prefix)
    local tag, id, slot = source:match("^([^@]+)@?([^@]*)@?(.*)$")
    local radius = seat.radius
    for _, key in ipairs(api.legal(g)) do
        local kind, a, b = parts(key)
        local function add(point, size, extra)
            if not point then return end
            local item = extra or {}
            item.position, item.radius, item.key, item.prefix = point,size or radius,key,prefix
            targets[#targets+1] = item
        end
        if (tag=="supply" and id=="disc" and kind=="space") or (tag=="reserve" and kind=="disc") then
            for _, p in pairs(data.slots[a]) do add(p,radius) end
        elseif tag=="card" then
            if (kind=="card" or kind=="from_hand") and a==id then
                local count = 0
                for i, n in ipairs(g.s.tableau) do
                    if n>0 and g.s.installed[i]<0 then count=count+1 end
                end
                add(seat.used[1],data.card_width*0.7)
                local p = seat.used[1+math.floor(count/data.fan_count)]
                local depth = (count%data.fan_count)*data.strip
                if depth~=0 or p~=seat.used[1] then
                    add({p[1],p[2],p[3]+depth},data.card_width*0.7)
                end
            elseif kind=="discard" and a==id then add(data.discard,data.card_width*0.65)
            elseif kind=="install" then
                local f = g.s.stack[#g.s.stack]
                if engine.rules.cards[f.params[2]+1].id==id then
                    for i, group in ipairs(data.columns) do
                        if a==group then
                            local p = seat.columns[i]
                            add({p[1],p[2],seat.edge-data.strip/2},data.card_width*0.7)
                        end
                    end
                end
            end
        elseif tag=="token" and kind=="support" then add(seat.support[tonumber(a)+1],radius)
        elseif kind=="mixed" and not prefix and (tag=="supply" or tag=="face") and
                ((a=="road")==(id=="road")) and id~="disc" then
            local probe = fork(g)
            api.apply(probe,key)
            options(probe,seat,source,targets,key)
        elseif kind=="road" and tag=="supply" and id=="road" then add(seat.anchors[a],radius*0.60)
        elseif kind=="terrain" and (tag=="supply" and id==b or tag=="face" and
                engine.rules.rounds.solo.faces[tonumber(id)+1].terrain==b) then
            local face = tag=="face" and tonumber(id)
            if not face or not engine.rules.rounds.solo.faces[face+1].supply or
                    not g.c.finite_special_supply then
                add(seat.anchors[a],radius,{face=face,cell=a})
            else
                local used = 0
                for _, n in ipairs(g.s.face) do if n==face then used=used+1 end end
                if used<engine.rules.rounds.solo.faces[face+1].supply then add(seat.anchors[a],radius,{face=face,cell=a}) end
            end
        elseif kind=="build" and tag=="row" and id==a then add(seat.anchors[b],radius,{slot=slot,building=id})
        elseif kind=="target" and tag=="rabbit" then add(seat.anchors[a],radius)
        elseif kind=="track" and (tag=="track" and id==a or tag=="train" and a==seat.rail_id) then
            local index = engine.index.tracks[a]+1
            local second = tag=="train" and id=="2"
            local current = (second and g.s.second or g.s.tracks)[index]
            local limit = engine.track_limit[index]
            local remaining = g.s.stack[#g.s.stack].remaining
            local first = math.min(limit,current+1)
            for n=first,math.min(limit,current+remaining) do
                local point
                if tag=="train" then
                    local ps = seat.rail[tostring(n)]
                    point = ps and ps[math.min(tonumber(id),#ps)]
                else point = seat.tracks[a].points[tostring(n)] end
                add(point,radius*0.65,{steps=math.max(1,n-current),track=a,marker=second and 1 or 0})
            end
        end
    end
end

local function transitions(g,t)
    if not (t.prefix or t.steps or t.slot or t.face) then return {t.key} end
    local probe, keys = fork(g), {}
    local function append(key)
        if not key then return false end
        api.apply(probe,key)
        keys[#keys+1] = key
        return true
    end
    if t.prefix then append(t.prefix) end
    for step=1,t.steps or 1 do
        local before = probe.s
        if step>1 then
            while api.actor(probe)=="chance" do keys[#keys+1]=api.resolve_chance(probe) end
            if not legal_option(probe,"track",t.track) then return end
        end
        append(t.key)
        local f = probe.s.stack[#probe.s.stack]
        if f and f.kind=="PROCEDURE_CHOICE" then
            local choice = f.params[1]
            if choice=="row" and t.slot and not append(legal_option(probe,choice,t.slot)) then return end
            if choice=="face" and t.face and not append(legal_option(probe,choice,tostring(t.face))) then return end
            if choice=="marker" and t.marker and not append(legal_option(probe,choice,tostring(t.marker))) then return end
        end
        if t.slot then
            for _, row in ipairs(engine.row_slots) do
                if row[1]==t.building and row[2]==t.slot and not probe.s.row_taken[row[3]+1] then return end
            end
        elseif t.face then
            for i, cell in ipairs(engine.cells) do
                if cell==t.cell and probe.s.face[i]~=t.face then return end
            end
        end
        if t.track then
            local i = engine.index.tracks[t.track]+1
            local field = t.marker==1 and "second" or "tracks"
            if probe.s[field][i]~=math.min(engine.track_limit[i],before[field][i]+1) then return end
        end
    end
    return keys
end

local held, pulled = {}, {}
local function seated(s,color)
    return s and s.game and not s.busy and color==s.color and Player[color].seated and api.actor(s.game)==0
end

function M.extracted(s,bag,obj)
    if render.taking(bag) or not s or not s.game or (obj.memo or ""):sub(1,4)=="SLT/" then return end
    local guid = bag.getGUID()
    local kind = guid==data.disc_bag and "disc" or data.seats[s.color].bags[guid]
    if kind then
        local source = "supply@"..kind
        pulled[obj.getGUID()] = source
        obj.memo = "SLT-pull/"..source
        obj.setLock(false)
        if obj.held_by_color then M.pickup(s,obj.held_by_color,obj) end
    end
end

function M.pickup(s,color,obj)
    local guid = obj.getGUID()
    local source = pulled[guid] or render.source(obj)
    local targets, valid = {}, {}
    render.leave()
    if seated(s,color) and source then
        options(s.game,data.seats[color],source,targets)
        for _, t in ipairs(targets) do
            local ok, keys = pcall(transitions,s.game,t)
            if ok and keys then t.keys=keys valid[#valid+1]=t end
        end
    end
    held[guid] = {color=color, source=source, state=s and s.game and s.game.s, targets=valid,
        position=obj.getPosition(),rotation=obj.getRotation()}
    render.destinations(valid)
end

local function restore(obj,h)
    local guid = obj.getGUID()
    held[guid] = nil
    if pulled[guid] then pulled[guid] = nil obj.destruct()
    elseif not render.return_to_scene(obj) and h then
        obj.setPosition(h.position)
        obj.setRotation(h.rotation)
    end
end

function M.clear()
    render.destinations()
    for guid,h in pairs(held) do
        local obj = getObjectFromGUID(guid)
        if obj then restore(obj,h) end
    end
    held = {}
end

function M.drop(s,color,obj)
    local guid = obj.getGUID()
    local h, p = held[guid], obj.getPosition()
    local target, best
    render.destinations()
    render.leave()
    if h and h.color==color and seated(s,color) and h.state==s.game.s then
        for _, t in ipairs(h.targets) do
            local d = (p.x-t.position[1])^2 + (p.z-t.position[3])^2
            if d<=t.radius^2 and (not best or d<best) then best,target = d,t end
        end
    end
    if target then
        local kind, a, b = parts(target.key)
        local dest
        if kind=="space" or kind=="disc" then dest="disc@"..a.."@"..b
        elseif kind=="road" or kind=="terrain" then dest=kind.."@"..a
        elseif kind=="build" then dest="building@"..b end
        local stock = pulled[guid]~=nil
        pulled[guid], held[guid] = nil,nil
        render.moved(obj)
        return target.keys, {obj=obj, stock=stock, dest=dest}
    end
    restore(obj,h)
    printToColor(seated(s,color) and "이 위치에는 놓을 수 없습니다" or "현재 차례의 좌석에서 조작하세요",color)
end

function M.allow_rotation(s,color,obj,flip,old)
    local source, key = render.source(obj)
    if not key then return true end
    local id = source and source:match("^tech@(.+)$")
    if flip~=old and id and seated(s,color) and legal_option(s.game,"flip",id) then return true end
    printToColor("지금은 회전할 수 없습니다",color)
    return false
end

function M.rotate(s,color,obj,flip,old)
    if flip==old then return end
    local source, key = render.source(obj)
    if not key then return end
    local id = source and source:match("^tech@(.+)$")
    render.return_to_scene(obj)
    if id and seated(s,color) then
        local key = legal_option(s.game,"flip",id)
        if key then return {key} end
    end
    printToColor("지금은 뒤집을 수 없습니다",color)
end

function M.allow_container(obj)
    return held[obj.getGUID()]==nil and pulled[obj.getGUID()]==nil and (obj.memo or ""):sub(1,4)~="SLT/"
end

return M
