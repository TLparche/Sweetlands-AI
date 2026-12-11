local actions = sl_require("shell.actions")
local ledger = sl_require("core.ledger")
local util = sl_require("core.util")
local hud = {}
local pages, rendered = {}, {}

local function set(id, key, value)
    value = tostring(value)
    local cache = id .. "." .. key
    if rendered[cache] ~= value then
        UI.setAttribute(id, key, value)
        rendered[cache] = value
    end
end

local function label(key)
    return SL_DATA.labels[key] or key
end

local function describe(e)
    if e.hud_label then return label(e.hud_label) .. (type(e.times) == "number" and " ×" .. e.times or "") end
    local op = e.op
    if op == "seq" then
        local parts = {}
        for _, child in ipairs(e.effects) do parts[#parts+1] = describe(child) end
        return table.concat(parts, " → ")
    end
    if e.res then
        local parts = {}
        for _, id in ipairs(util.keys(e.res)) do
            parts[#parts+1] = label(id) .. " " .. (type(e.res[id]) == "number" and e.res[id] or "?")
        end
        return label(op) .. " " .. table.concat(parts, " · ")
    end
    local id = e.track or e.kind
    local n = e.steps or e.max or e.n or e.q
    return label(id or op) .. (type(n) == "number" and " ×" .. n or "")
end


local function history()
    local lines = {"원장"}
    local tail = ledger.tail(5)
    for _, row in ipairs(tail) do
        local parts = {}
        for _, id in ipairs(util.keys(row.deltas)) do
            local n = row.deltas[id]
            parts[#parts+1] = label(id) .. (n >= 0 and "+" or "") .. n
        end
        local space, slot = row.note:match("^([^.]+)%.(.+)$")
        local detail = space and label(space) .. " " .. slot or label(row.note)
        lines[#lines+1] = row.seq .. " " .. row.color .. " " .. detail .. "  " .. table.concat(parts, " ")
    end
    return table.concat(lines, "\n")
end

local function page_count(count, size)
    return math.max(1, math.ceil(count / size))
end

local function ordered(queue)
    local list = {}
    for _, group in ipairs({queue.items, queue.choices}) do
        for index, entry in ipairs(group) do
            list[#list+1] = {entry=entry, index=index, order=entry.order or #list+1}
        end
    end
    table.sort(list, function(a, b)
        if a.entry.seq ~= b.entry.seq then return a.entry.seq < b.entry.seq end
        return a.order < b.order
    end)
    return list
end

local phases = {income="수입", track="트랙", tile="배치", choice="선택", action="행동"}
local function heading(first, round)
    if not first then return "대기 중" end
    local origin = first.entry.origin
    local phase = SL.state.phase
    local title = "라운드 " .. (round or "?") .. " · " .. (phase and label(phase) or phases[origin] or "행동")
    if origin and (SL_DATA.spaces or {})[origin] then title = title .. " · " .. label(origin) end
    return title
end

local badges = {choice="?", gain="+", pay="−", gain_income="↑", track="↗", points="★", draw="▤"}
local function visual(prefix, id, key, alternate)
    local icons = SL_DATA.hud_icons or {}
    local image = icons[key] or icons[alternate]
    set(prefix .. id, "active", image ~= nil)
    if image then set(prefix .. id, "image", image) end
    set(prefix .. id .. "badge", "active", image == nil)
    if not image then
        set(prefix .. id .. "badge", "text", badges[alternate] or "◆")
        set(prefix .. id .. "badge", "color", alternate == "pay" and "#FFBD98" or "#9FE1DB")
    end
end

local function render(color, last, round)
    local prefix = "sl_" .. color .. "_"
    local queue = actions.queue(color)
    pages[color] = pages[color] or {items=1, options=1}
    local page, steps = pages[color], ordered(queue)
    local rows, buttons = SL_DATA.hud_rows, SL_DATA.hud_options
    local count = page_count(#steps, rows)
    page.items = math.min(page.items, count)
    local choice = queue.choices[1]
    if page.choice ~= choice then page.options = 1 end
    page.choice = choice
    local options = page_count(choice and #choice.options or 0, buttons)
    page.options = math.min(page.options, options)
    page.steps, page.bindings = steps, {}
    local height = 12
    local function show(id, visible, size)
        set(prefix .. id, "active", not not visible)
        if visible then
            set(prefix .. id, "preferredHeight", size)
            height = height + size + 2
        end
    end
    show("header", true, 32)
    set(prefix .. "header", "text", heading(steps[1], round))
    for i = 1, rows do
        local index = (page.items-1)*rows+i
        local step = steps[index]
        local entry = step and step.entry
        local selecting = entry and entry.options ~= nil
        local choosing = selecting and entry == choice
        show("row" .. i, entry, 32)
        if entry then
            local e = entry.effect or {op="choice"}
            local key, title = e.track or e.op, nil
            if not selecting and SL.board_tools then
                local selected, _, variant = SL.board_tools.selection(entry)
                if selected then key, title = selected, (variant or label(selected)) .. " ↻" end
            end
            visual(prefix, "icon" .. i, key, e.op)
            local accent = index == 1 and "#9BF2CE" or "#CEDDDF"
            set(prefix .. "number" .. i, "text", tostring(index))
            set(prefix .. "number" .. i, "color", accent)
            set(prefix .. "count" .. i, "color", accent)
            set(prefix .. "count" .. i, "text", "×" .. (entry.remaining or entry.pick))
            set(prefix .. "row" .. i, "color", index == 1 and "#305950" or "#20363B")
            set(prefix .. "item" .. i, "text", title or (selecting and "선택 대기" or label(key)))
            for _, cmd in ipairs({"less","done"}) do set(prefix .. cmd .. i, "active", not selecting) end
            if SL.board_tools then
                local physical = not selecting and e.op ~= "draw"
                set(prefix .. "fetch" .. i, "active", physical)
                set(prefix .. "marks" .. i, "active", physical)
                set(prefix .. "item" .. i, "interactable", title ~= nil)
            end
        end
        for j = 1, buttons do
            local n = (i-1)*buttons+j
            local opt_index = (page.options-1)*buttons+j
            local option = choosing and entry.options[opt_index]
            show("optrow" .. n, option, 26)
            if option then
                local key = option.hud_label or option.track or option.kind or
                    (option.res and util.keys(option.res)[1]) or option.op
                visual(prefix, "opticon" .. n, key, option.op)
                set(prefix .. "option" .. n, "text", describe(option))
                page.bindings[n] = opt_index
            end
        end
        show("more" .. i, choosing and options > 1, 24)
    end
    show("next", count > 1, 24)
    if count > 1 then set(prefix .. "next", "text", "다음 순서  " .. page.items .. "/" .. count) end
    local warning = actions.warnings[color] or ""
    set(prefix .. "warning", "text", warning)
    local _, breaks = warning:gsub("\n","")
    show("warning", warning ~= "", 26*(1+breaks))
    show("tools", true, 28)
    if SL.round then SL.round.render(color, page, prefix, set, describe, show) end
    if SL.board_tools then SL.board_tools.render(color, prefix, set, show, page.pass) end
    show("ledger", page.history, 132)
    if page.history then set(prefix .. "ledger", "text", history() .. "\nUndo · 카드와 보드 이동은 직접 되돌리세요") end
    set(prefix .. "undo", "interactable", last ~= nil and last.color == color)
    set(prefix .. "content", "height", height)
    set(prefix .. "panel", "height", math.min(height, 520))
    set(prefix .. "scroll", "vertical", height > 520)
end

function hud.refresh()
    local round = actions.round()
    if UI.loading then return end
    local last = ledger.tail(1)[1]
    for color in pairs(SL_DATA.roles.counters) do render(color, last, round) end
end

function SL_hud_click(player, value, id)
    local color, command, number = id:match("^sl_(%w+)_(%a+)(%d*)$")
    if player.color ~= color or not pages[color] then return end
    local page, queue = pages[color], actions.queue(color)
    local rows, buttons = SL_DATA.hud_rows, SL_DATA.hud_options
    local i = tonumber(number)
    local step = i and page.steps[(page.items-1)*rows+i]
    local entry = step and step.entry
    local item = step and queue.items[step.index] == entry and entry
    if command == "undo" then actions.undo(color)
    elseif command == "next" then
        page.items = page.items % page_count(#page.steps, rows) + 1
    elseif command == "more" and entry and entry == queue.choices[1] then
        page.options = page.options % page_count(#entry.options, buttons) + 1
    elseif command == "option" and page.bindings[i] and page.choice == queue.choices[1] then
        local index = page.bindings[i]
        page.options = 1
        actions.choose(color, index)
    elseif (command == "less" or command == "done") and item then
        actions.placement(color, step.index, command == "done")
    elseif command == "history" or command == "round" or command == "mode" then
        page[command] = not page[command]
    elseif command == "pass" and SL.board_tools then
        page.pass = not page.pass
        if page.pass then SL.board_tools.click(color, command) end
    elseif command == "confirm" and page.pass and SL.board_tools then
        SL.board_tools.click(color, command)
    elseif command == "item" or command == "fetch" or command == "marks" then
        if item and SL.board_tools then SL.board_tools.click(color, command, item) end
    elseif SL.round then SL.round.click(color, command, i, page) end
    hud.refresh()
end

function hud.start()
    rendered = {}
    hud.refresh()
    Wait.time(hud.refresh, 1, -1)
end

actions.refresh = hud.refresh
return hud
