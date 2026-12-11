local actions = sl_require("shell.actions")
local counters = sl_require("shell.counters")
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
    if e.hud_label then return label(e.hud_label) end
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
    return label(id or op) .. (type(n) == "number" and " " .. n or "")
end

local function summary(color, mapping)
    local groups = {res={}, income={}, points={}}
    for _, id in ipairs(util.keys(mapping)) do
        local ok, value = pcall(counters.read, color, id)
        local group, name = id:match("^(%w+)%.(.+)$")
        local names = groups[group or "res"]
        local title = group == "income" and label(name) or label(id)
        names[#names+1] = title .. " " .. tostring(ok and value or "?")
    end
    return color .. "  ·  " .. table.concat(groups.res, "  ") ..
        "\n수입  " .. table.concat(groups.income, "  ") .. "\n점수  " .. table.concat(groups.points, "  ")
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
    return table.concat(lines, "\n"), tail[#tail]
end

local function page_count(count, size)
    return math.max(1, math.ceil(count / size))
end

local function render(color, mapping, lines, last)
    local prefix = "sl_" .. color .. "_"
    local queue = actions.queue(color)
    pages[color] = pages[color] or {items=1, options=1}
    local page = pages[color]
    local rows, buttons = SL_DATA.hud_rows, SL_DATA.hud_options
    local count = page_count(#queue.items, rows)
    page.items = math.min(page.items, count)
    set(prefix .. "summary", "text", summary(color, mapping))
    if SL.round then SL.round.render(color, page, prefix, set, describe) end
    set(prefix .. "warning", "text", actions.warnings[color] or "")
    set(prefix .. "pending", "text", "남은 배치 · " .. #queue.items)
    for i = 1, rows do
        local item = queue.items[(page.items-1)*rows+i]
        set(prefix .. "row" .. i, "active", item ~= nil)
        if item then
            set(prefix .. "item" .. i, "text", label(item.effect.track or item.effect.op) .. "  " .. item.remaining)
            if SL.board_tools then SL.board_tools.item(prefix, i, item, set, label) end
        end
    end
    set(prefix .. "next", "active", count > 1)
    local choice = queue.choices[1]
    count = page_count(choice and #choice.options or 0, buttons)
    page.options = math.min(page.options, count)
    set(prefix .. "choice", "text", choice and "선택 대기 · " .. #queue.choices .. "  (남은 선택 " .. choice.pick .. ")" or "선택 대기 · 0")
    for i = 1, buttons do
        local option = choice and choice.options[(page.options-1)*buttons+i]
        local id = prefix .. "option" .. i
        set(id, "active", option ~= nil)
        if option then set(id, "text", describe(option)) end
    end
    set(prefix .. "more", "active", count > 1)
    set(prefix .. "ledger", "text", lines)
    set(prefix .. "undo", "interactable", last ~= nil and last.color == color)
    if SL.board_tools then SL.board_tools.render(color, prefix, set) end
end

function hud.refresh()
    actions.round()
    if UI.loading then return end
    local lines, last = history()
    for color, mapping in pairs(SL_DATA.roles.counters) do render(color, mapping, lines, last) end
end

function SL_hud_click(player, value, id)
    local color, command, number = id:match("^sl_(%w+)_(%a+)(%d*)$")
    if player.color ~= color or not pages[color] then return end
    local page, queue = pages[color], actions.queue(color)
    local rows, buttons = SL_DATA.hud_rows, SL_DATA.hud_options
    if SL.round then SL.round.click(color, command, tonumber(number), page) end
    if command == "undo" then actions.undo(color)
    elseif command == "next" then
        page.items = page.items % page_count(#queue.items, rows) + 1
    elseif command == "more" and queue.choices[1] then
        page.options = page.options % page_count(#queue.choices[1].options, buttons) + 1
    elseif command == "option" and tonumber(number) then
        local index = (page.options-1)*buttons+tonumber(number)
        page.options = 1
        actions.choose(color, index)
    elseif (command == "less" or command == "done") and tonumber(number) then
        actions.placement(color, (page.items-1)*rows+tonumber(number), command == "done")
    elseif SL.board_tools then
        SL.board_tools.click(color, command, queue.items[(page.items-1)*rows+(tonumber(number) or 0)])
    end
    hud.refresh()
end

function hud.start()
    rendered = {}
    hud.refresh()
    Wait.time(hud.refresh, 1, -1)
end

actions.refresh = hud.refresh
return hud
