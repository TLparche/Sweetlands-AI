local api = sl_require("engine")
local util = sl_require("core.util")
local render = sl_require("table.render")
local engine, data = SL_DATA.engine, SL_DATA.table
local M = {}
local parts = {}
for _, row in ipairs(engine.actions) do parts[row[1]] = row end

local words = {
    TURN="행동 선택", DISCARD="버릴 카드", PLACE_ROAD="도로 놓기", PLACE_TERRAIN="지형 놓기",
    BUILD="건설", TRACK="트랙 전진", TARGET="배치 위치", CHOICE="보상 선택", PAY_CHOICE="비용 선택",
    DRAW_PICK="카드 뽑기", support="지원 열", search="카드 검색", from_hand="손에서 설치",
    row="건물 칸", face="지형 면", marker="마커", mixed="배치", install="자동화",
    allocate="배분", industry="산업", tech="기술", ability_order="능력 순서",
    pass="패스", stop="그만", card="카드 사용", discard="버리기", space="행동칸",
    target="위치", terrain="지형", road="도로", build="건설", track="트랙", choice="선택",
    pay_choice="지불", convert="교환", draw_one="한 장 뽑기", group="그룹", flip="뒤집기",
    disc="디스크 사용", accept="적용", decline="건너뛰기", ability="능력", ["repeat"]="반복"
}
local function label(k) return data.labels[k] or words[k] or k end

local function effect(e)
    if not e then return "" end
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

local function option(key, g)
    local row = parts[key]
    local start = row[2] == "procedure" and 3 or 2
    local bits, icon = {}, nil
    for i = start,#row do
        local k = row[i]
        bits[#bits+1] = label(k)
        icon = data.icons[k] or icon
        local ci = engine.index.cards[k]
        if ci then
            local icons = engine.rules.cards[ci+1].icons
            local names = {}
            for _, symbol in ipairs(icons) do names[#names+1] = data.card_icons[symbol] or symbol end
            if #names > 0 then bits[#bits+1] = "◇ "..table.concat(names," · ") end
            icon = data.icons.draw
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
                    bits[#bits+1] = label(tile.id)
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
            local pages = math.max(1, math.ceil(#options/s.page_size))
            seat.page = math.max(1,math.min(seat.page,pages))
            seat.options = options
            value("phase", setup and "캐릭터와 영지 선택" or terminal and "최종 점수" or
                "라운드 "..s.game.s.round.."  ·  "..label(view.decision or view.kind))
            value("count", setup and "선택 후 시작을 누르세요" or terminal and tostring(api.scores(s.game)[1]) or
                "남은 횟수 "..view.remaining.."    "..seat.page.." / "..pages)
            for i = 1,s.page_size do
                local index = (seat.page-1)*s.page_size+i
                local key = options[index]
                active("row"..i, key ~= nil)
                if key then
                    local text, image
                    if setup then
                        text = key == data.side and "영지 "..data.side_label or label(key)
                        if key == seat.character or key == seat.side then text = "✓ "..text end
                    else text, image = option(key,s.game) end
                    value("n"..i, index)
                    attr("pick"..i,"text",text)
                    attr("pick"..i,"interactable",not s.busy)
                    active("icon"..i,image)
                    active("icon"..i.."badge",not image)
                    if image then attr("icon"..i,"image",image) end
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
    local n = tonumber(cmd:match("^pick(%d+)$"))
    if not n then return cmd, nil, seat end
    if n < 1 or n > s.page_size then return end
    return "pick",seat.options[(seat.page-1)*s.page_size+n],seat
end

function M.hover(s, player, id)
    if not s.game or s.busy then return end
    local _, key = M.control(s,player,id)
    if key then render.highlight(player.color,parts[key],id) end
end

function M.reveals(log)
    local result = {}
    for _, key in ipairs(log) do
        local row = parts[key]
        if row[2] == "chance_block" then
            result[row[3]] = result[row[3]] or {}
            table.insert(result[row[3]],row[4])
        end
    end
    return result
end

return M
