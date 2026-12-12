local api = sl_require("engine")
local util = sl_require("core.util")
local render = sl_require("table.render")
local engine, data = SL_DATA.engine, SL_DATA.table
local M = {}
local intent = sl_require("table.intent")
local parts = intent.actions

local function label(k) return data.labels[k] or tonumber(k) and tostring(k) or "선택" end

local function effect(e)
    if not e then return "" end
    if e.effects or e.options then
        local names = {}
        for _, v in ipairs(e.effects or e.options) do names[#names+1] = effect(v) end
        return table.concat(names,e.options and " / " or " + ")
    end
    if e.effect then return label(e.op).." "..effect(e.effect) end
    local bits = {label(e.op)}
    for _, k in ipairs({"kind","track","building","terrain","group","q","steps","n"}) do
        if type(e[k]) == "string" or type(e[k]) == "number" then bits[#bits+1] = label(e[k]) end
    end
    for _, id in ipairs(util.keys(e.res or {})) do
        local n = e.res[id]
        bits[#bits+1] = label(id)..(type(n) == "number" and " ×"..n or "")
    end
    return table.concat(bits," ")
end

local function tile_label(tile)
    local labels = {}
    for _, ability in ipairs(tile.abilities) do labels[#labels+1] = effect(ability.effect) end
    return table.concat(labels," / ")
end

local function option(key, g)
    local row = parts[key]
    local start = row[2] == "procedure" and 3 or 2
    local bits, icon = {}, nil
    for i = start,#row do
        local k = row[i]
        local text = label(k)
        if data.site_labels[k] then text = data.site_labels[k]
        elseif i>=start+1 and row[start]=="support" then text = (tonumber(k)+1).."열"
        elseif engine.index.tech_tiles[k] then text = tile_label(engine.rules.tech_tiles[engine.index.tech_tiles[k]+1])
        elseif i>start and row[start]=="face" then text = effect(engine.rules.rounds.solo.faces[tonumber(k)+1].rewards[1])
        elseif i>start and (row[start]=="marker" or row[start]=="ability") then text = (tonumber(k)+1).."번째"
        end
        bits[#bits+1] = text
        icon = data.icons[k] or icon
        local ci = engine.index.cards[k]
        if ci then
            local icons = engine.rules.cards[ci+1].icons
            local names = {}
            for _, symbol in ipairs(icons) do names[#names+1] = (data.card_icons[symbol] or "").." "..label(symbol) end
            if #names > 0 then bits[#bits+1] = "◇ "..table.concat(names," · ") end
            icon = data.icons[engine.rules.cards[ci+1].color] or data.icons.draw
        end
    end
    if row[start] == "choice" or row[start] == "pay_choice" then
        local frame = g.s.stack[#g.s.stack]
        for _, pair in ipairs(frame.params) do
            if tostring(pair[1]) == row[start+1] then bits[#bits+1] = effect(pair[2]) end
        end
    elseif row[start] == "support" then
        local offset = 0
        local index = tonumber(row[start+1])+1
        for i, group in ipairs(engine.rules.rounds.solo.support) do
            for _ in ipairs(group) do
                offset = offset+1
                if i == index then
                    local tile = engine.rules.support_tiles[g.s.support_board[offset]+1]
                    bits[#bits+1] = tile_label(tile)
                    icon = data.icons[tile.id] or icon
                end
            end
        end
    end
    return table.concat(bits," · "), icon
end

function M.refresh(s)
    for _, color in ipairs(util.keys(data.seats)) do
        local p = "table_"..color.."_"
        local function attr(k,a,v) UI.setAttribute(p..k,a,tostring(v)) end
        local function active(k,v) attr(k,"active",v and "true" or "false") end
        local function value(k,v) UI.setValue(p..k,tostring(v)) end
        active("panel", not s.color or s.color == color)
        if not s.color or s.color == color then
            local setup = not s.game
            local seat = s.seats[color]
            local view = not setup and api.view(s.game,0)
            local terminal = view and view.kind == "terminal"
            local options = view and view.options or {}
            if setup then
                for _, ch in ipairs(engine.rules.characters) do options[#options+1] = ch.id end
                options[#options+1] = data.side
            end
            local free = false
            if not setup then
                local filtered = {}
                for _, key in ipairs(options) do
                    local convert = parts[key][2]=="convert"
                    free = free or convert
                    if seat.mode=="all" or seat.mode=="free" and convert or
                        not seat.mode and not convert and (not intent.physical(key) or parts[key][3]=="install") then
                        filtered[#filtered+1] = key
                    end
                end
                if seat.mode=="free" and not free then seat.mode=nil return M.refresh(s) end
                options = filtered
            end
            active("all",not setup and not terminal)
            active("free",free)
            attr("all","text",seat.mode=="all" and "목록 닫기" or "모든 선택지")
            attr("free","text",seat.mode=="free" and "교환 닫기" or "자유행동")
            local pages = math.max(1, math.ceil(#options/s.page_size))
            local visible = math.min(s.page_size, #options-(math.min(seat.page,pages)-1)*s.page_size)
            local trading = seat.mode=="free"
            local prefix, control = trading and "free_" or "", trading and "trade" or "pick"
            local group = trading and "exchanges" or "choices"
            active("exchanges",trading and visible>0)
            active("choices",not trading and visible>0)
            attr(group,"preferredHeight",visible*32)
            attr("panel","height",terminal and 304 or 110+visible*32)
            seat.page = math.max(1,math.min(seat.page,pages))
            seat.options = options
            value("phase", setup and "캐릭터와 영지 선택" or terminal and "최종 점수" or
                "라운드 "..s.game.s.round.."  ·  "..label(view.decision or view.kind))
            local hint = "선택 후 시작을 누르세요"
            if terminal then hint = "합계 "..api.scores(s.game)[1]
            elseif view then
                local kind = view.decision or view.kind
                hint = data.prompts[kind] or (label(kind).." 항목을 고르세요")
                hint = string.format(hint,view.remaining)
                if view.remaining>1 and kind~="DISCARD" then hint = hint.." · 남은 횟수 "..view.remaining end
                for i, score in ipairs(engine.rules.score_kinds) do
                    local n = s.game.s.points[i]
                    if data.points[score.id] and (n<0 or n>=#data.score_track) then
                        hint = hint.." · "..label(score.id).." "..n
                    end
                end
            end
            value("count",hint)
            attr("next","text",seat.page.."/"..pages.." ›")
            for i = 1,s.page_size do
                local index = (seat.page-1)*s.page_size+i
                local key = options[index]
                active(prefix.."row"..i, key ~= nil)
                if key then
                    local text, image
                    if setup then
                        text = key == data.side and "영지 "..data.side_label or label(key)
                        if key == seat.character or key == seat.side then text = "✓ "..text end
                    else text, image = option(key,s.game) end
                    value(prefix.."n"..i, index)
                    attr(control..i,"text",text)
                    attr(control..i,"interactable",not s.busy)
                    active(prefix.."icon"..i,image)
                    active(prefix.."icon"..i.."badge",not image)
                    if image then attr(prefix.."icon"..i,"image",image) end
                end
            end
            active("prev",seat.page > 1)
            active("next",seat.page < pages)
            active("start",setup)
            attr("start","interactable",seat.character ~= nil and seat.side ~= nil)
            active("undo",not setup and #s.marks>0)
            active("score",terminal)
            attr("auto","text",(setup and seat.auto or not setup and s.auto) and "필수 자동 ✓" or "필수 수동")
            if terminal then
                local items, scores = {}, api.breakdown(s.game)
                for _, rule in ipairs(engine.rules.scoring) do
                    if rule.enabled then items[#items+1] = label(rule.id).." "..scores[rule.id] end
                end
                local lines = {}
                for i=1,#items,2 do lines[#lines+1] = items[i]..(items[i+1] and "    "..items[i+1] or "") end
                for _, limit in ipairs(engine.rules.rounds.solo_thresholds_exclusive) do
                    lines[#lines+1] = tostring(limit).." 초과  "..(api.scores(s.game)[1]>limit and "달성" or "미달성")
                end
                value("score",table.concat(lines,"\n"))
            end
        end
    end
end

function M.control(s, player, id)
    local color = player.color
    local seat = s.seats[color]
    if not seat or not Player[color].seated or s.color and color ~= s.color then return end
    local prefix = "table_"..color.."_"
    if type(id) ~= "string" or id:sub(1,#prefix) ~= prefix then return end
    local cmd = id:sub(#prefix+1)
    local control = seat.mode=="free" and "trade" or "pick"
    local n = tonumber(cmd:match("^"..control.."(%d+)$"))
    if not n then return cmd, nil, seat end
    if n < 1 or n > s.page_size then return end
    return "pick",seat.options[(seat.page-1)*s.page_size+n],seat
end

function M.hover(s, player, id)
    if not s.game or s.busy then return end
    local _, key = M.control(s,player,id)
    if key then render.highlight(player.color,parts[key],id) end
end

function M.journal(log)
    local result = {reveals={},order={}}
    for i, key in ipairs(log) do
        local row = parts[key]
        if row[2] == "chance_block" then
            local reveals = result.reveals
            reveals[row[3]] = reveals[row[3]] or {}
            table.insert(reveals[row[3]],row[4])
        elseif row[2]=="card" then result.order[row[3]]=i
        elseif row[2]=="procedure" and row[3]=="from_hand" then result.order[row[4]]=i
        end
    end
    return result
end

return M
