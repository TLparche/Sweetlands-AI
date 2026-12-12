local actions = sl_require("shell.actions")
local json = sl_require("core.json")
local chain = sl_require("core.chain")
local data = SL_DATA.round_tools
local solo = {cards={}}

function solo.enabled()
    if solo.override ~= nil then return solo.override end
    local count = 0
    for _, p in ipairs(Player.getPlayers()) do
        if SL_DATA.roles.counters[p.color] then count = count + 1 end
    end
    return count == 1
end

function solo.reveal(deck, id)
    local r = actions.round()
    if not r or not solo.enabled() then return end
    local selected = solo.cards[tostring(r)] or {}
    if selected[deck.id] ~= id then
        selected[deck.id] = id
        solo.cards[tostring(r)] = selected
        actions.changed("solo_card")
    end
end

function solo.snapshot(observe)
    local result = {enabled=solo.enabled(), cards=json.array(), blocked=json.array()}
    if not result.enabled then return result end
    local selected = solo.cards[tostring(actions.round())] or {}
    local seen = {}
    for _, deck in ipairs(data.decks) do
        local chosen = selected[deck.id]
        local note = observe == true and not chosen and deck.native and _G[deck.native]
        for _, card in ipairs(deck.cards) do
            if chosen == card.id or (note and note == card.label) then
                table.insert(result.cards, card.id)
                for _, block in ipairs(card.blocks) do
                    local key = block.space .. "." .. block.slot
                    if not seen[key] then
                        table.insert(result.blocked, block)
                        seen[key] = true
                    end
                end
            end
        end
    end
    return result
end

function actions.blocked(space, slot)
    for _, block in ipairs(solo.snapshot().blocked) do
        if block.space == space and block.slot == slot then return true end
    end
    return false
end

local function capture()
    if not solo.enabled() then return end
    for _, deck in ipairs(data.decks) do
        local note = deck.native and _G[deck.native]
        for _, card in ipairs(deck.cards) do
            if note and card.label == note then solo.reveal(deck, card.id); break end
        end
    end
end

for _, event in ipairs(data.solo_events) do
    if type(_G[event]) == "function" then chain(event, capture) end
end

function solo.click(command, index)
    if command == "solo" then
        solo.override = not solo.enabled()
        actions.changed("solo_mode")
    elseif command == "deck" and index and solo.enabled() then
        local deck = data.decks[index]
        if not deck or #deck.cards == 0 then return end
        local selected = solo.cards[tostring(actions.round())] or {}
        local next_index = 1
        for i, card in ipairs(deck.cards) do
            if selected[deck.id] == card.id then next_index = i % (#deck.cards+1)+1 end
        end
        local card = deck.cards[next_index]
        solo.reveal(deck, card and card.id)
    end
end

function solo.render(page, prefix, set, show)
    local view = solo.snapshot()
    set(prefix .. "solo", "text", view.enabled and "1인 · 켜짐" or "1인 · 꺼짐")
    show("solo", page.mode, 28)
    show("solobar", page.mode and view.enabled, 28)
    show("soloinfo", page.mode and view.enabled, 66)
    if not view.enabled then return end
    local selected = solo.cards[tostring(actions.round())] or {}
    for i, deck in ipairs(data.decks) do
        local title = "공개 선택"
        for _, card in ipairs(deck.cards) do
            if selected[deck.id] == card.id then title = card.label .. " (" .. card.id .. ")" end
        end
        set(prefix .. "deck" .. i, "text", deck.id .. " · " .. title)
    end
    local labels = {}
    for _, block in ipairs(view.blocked) do
        table.insert(labels, (SL_DATA.labels[block.space] or block.space) .. "/" .. block.slot)
    end
    set(prefix .. "soloinfo", "text", "봉쇄 · " .. table.concat(labels, ", ") ..
        "\n패스 후 비운 지원 칸에 토큰 배치 / 점수 > " .. table.concat(data.thresholds, " / > "))
end

return solo
