local actions = sl_require("shell.actions")
local counters = sl_require("shell.counters")
local effects = sl_require("core.effects")
local tracks = sl_require("shell.tracks")
local data = SL_DATA.round_tools
local income = {history={}, selections={}}

local function key(r)
    return tostring(r)
end

local function source_key(source, r)
    local scope = source.section == "support_tiles" and key(r) or "owned"
    return scope .. "." .. source.section .. "." .. source.id
end

local function selected(color, source, r)
    local value = (income.selections[color] or {})[source_key(source, r)]
    if value ~= nil then return value end
    local index = source.section == "characters" and 1 or source.section == "personal_boards" and 2
    if index then
        for guid, ids in pairs(data.characters[color] or {}) do
            if ids[index] == source.id and getObjectFromGUID(guid) then return true end
        end
    end
    return false
end

local function plan(color, r)
    local list, collected = {}, {}
    local function collect(section)
        if collected[section] then return end
        collected[section] = true
        for _, source in ipairs(data.sources) do
            if source.section == section and selected(color, source, r) then
                for _, e in ipairs(source.effects) do
                    table.insert(list, {effect=e, label=source.label})
                end
            end
        end
    end
    for _, e in ipairs(data.income) do
        if e.op == "collect" and e.trigger == "income" then
            collect(e.section)
            if e.section == "characters" then
                collect("tech_tiles")
                collect("personal_boards")
            end
        elseif e.op ~= "reveal_blocks" then
            table.insert(list, {effect=e, label=e.op})
        end
    end
    for _, section in ipairs({"support_tiles", "characters", "tech_tiles", "personal_boards"}) do collect(section) end
    if #list == 0 then table.insert(list, {effect={op="seq", effects={}}, label="수입"}) end
    return list
end

local function context(color, r)
    local counts = {}
    for id, selector in pairs(data.selectors) do
        if selector.metric == "income" then
            local ok, n = pcall(counters.read, color, "income." .. selector.resource)
            if ok then counts[id] = n end
        elseif selector.metric == "round_draw" then
            counts[id] = data.native_draw and 0 or data.draw[r]
        elseif selector.metric == "active_draw_areas" and data.native_draw then
            counts[id] = 0
        end
    end
    return {counts=counts, diamond=SL_DATA.diamond, score_counters=SL_DATA.score_counters}
end

function income.run(color)
    if data.unbound and data.unbound[color] then
        actions.warn(color, "연결되지 않은 수입 버튼입니다. 원본 보드에서 수입을 처리하세요")
        return
    end
    local r = actions.round()
    if not r then actions.warn(color, "라운드 마커 위치를 확인하세요"); return end
    local rounds = income.history[color] or {}
    local record = rounds[key(r)]
    if record and record.step == #record.plan and not record.waiting then
        actions.warn(color, "이미 처리한 수입 단계입니다")
        return
    end
    if #actions.queue(color).choices > 0 then
        actions.warn(color, "대기 중인 선택을 마쳐 주세요")
        return
    end
    actions.warnings[color] = ""
    record = record or {step=0, plan=plan(color, r)}
    for i = record.step+1, #record.plan do
        local item = record.plan[i]
        local e = item.effect
        if e.op == "allocate_steps" then e = tracks.allocate(color, e) end
        local result = effects.evaluate(e, context(color, r))
        local row = actions.apply(color, result, "income", item.label)
        if not row then return end
        record.step = i
        record.waiting = #result.choices > 0
        rounds[key(r)], income.history[color] = record, rounds
        actions.changed("income")
        if #result.choices > 0 or #result.unsupported > 0 then return end
    end
end

function actions.on_choice(color)
    local record = (income.history[color] or {})[key(actions.round())]
    if record and record.waiting and #actions.queue(color).choices == 0 then
        record.waiting = false
        if record.step < #record.plan then income.run(color)
        else actions.changed("income") end
    end
end

function income.undo(row)
    local rounds = income.history[row.color]
    local record = rounds and rounds[key(row.round)]
    if record then
        record.step = record.step - 1
        record.waiting = false
        if record.step == 0 then rounds[key(row.round)] = nil end
    end
end

function income.click(color, command, page)
    local r = actions.round()
    if command == "income" then income.run(color)
    elseif command == "sources" then page.sources = not page.sources
    elseif command == "browse" and #data.sources > 0 then
        page.source = (page.source or 1) % #data.sources + 1
    elseif command == "select" and r and page.sources then
        local row = data.sources[page.source or 1]
        if row then
            if (income.history[color] or {})[key(r)] then
                actions.warn(color, "시작한 수입 단계의 능력 목록은 고정됩니다")
                return
            end
            local on = selected(color, row, r)
            income.selections[color] = income.selections[color] or {}
            income.selections[color][source_key(row, r)] = not on
            actions.changed("income_selection")
        end
    end
end

function income.render(color, page, prefix, set, describe, show)
    local r = actions.round()
    local record = (income.history[color] or {})[key(r)]
    local status = record and (record.step == #record.plan and "완료" or "계속") or "시작"
    if record and record.waiting then status = "선택 대기" end
    show("income", page.round, 28)
    set(prefix .. "income", "text", "수입 처리 · " .. status)
    local row = data.sources[page.source or 1]
    show("sourcebar", page.sources and row, 28)
    local info = "지원 타일·보유 능력 확인 / 정리 손패 " .. data.keep
    if data.native_draw then info = info .. " / 기본 손패는 원본 배분" end
    if page.sources and row then
        local source = row.label .. (selected(color, row, r) and " · 적용 · " or " · 미적용 · ") ..
            describe(row.effects[1])
        set(prefix .. "sourceinfo", "text", source)
    end
    show("sourceinfo", page.sources and row, 46)
    show("roundinfo", page.round, 66)
    set(prefix .. "roundinfo", "text", info .. "\n복수 마커 트랙은 수동 진행 / 장벽·최초 도착 확인")
end

SL.on_hook("round.income", "pre", function(p)
    local color = data.owners[p.guid]
    if not color then return true end
    income.run(color)
    return false
end)
return income
