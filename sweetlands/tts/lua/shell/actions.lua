local effects = sl_require("core.effects")
local ledger = sl_require("core.ledger")
local json = sl_require("core.json")
local util = sl_require("core.util")
local counters = sl_require("shell.counters")
local basic = sl_require("shell.state_basic")
local notify = sl_require("shell.notify")
local state = sl_require("shell.state")
local actions = {warnings={}}
local pending, receipts = {}, {}

function actions.queue(color)
    if not pending[color] then
        pending[color] = {items=json.array(), choices=json.array()}
    end
    return pending[color]
end

function actions.save()
    return {pending=pending, receipts=receipts}
end

function actions.restore(saved)
    assert(type(saved.pending) == "table" and type(saved.receipts) == "table", "invalid action history")
    for _, row in pairs(saved.pending) do
        assert(type(row.items) == "table" and type(row.choices) == "table", "invalid pending queue")
    end
    pending, receipts = saved.pending, saved.receipts
end

state.register("pending", function() return pending end)

function actions.round()
    local ids = SL_DATA.roles["marker.round"]
    if ids and ids[1] and SL_DATA.round_x then
        state.round = nil
        local marker = getObjectFromGUID(ids[1])
        if marker then
            local x = marker.getPosition().x
            for i, position in ipairs(SL_DATA.round_x) do
                if math.abs(x - position) <= SL_DATA.round_tolerance then state.round = i; break end
            end
        end
    end
    return state.round
end

local function refresh()
    if actions.refresh then
        local ok, reason = pcall(actions.refresh)
        if not ok then SL.log.error(reason) end
    end
end

local function warn(color, message)
    local previous = actions.warnings[color]
    actions.warnings[color] = previous and previous ~= "" and previous .. "\n" .. message or message
    if broadcastToColor then pcall(broadcastToColor, "[SL] " .. message, color)
    else pcall(broadcastToAll, "[SL] " .. color .. " · " .. message) end
    refresh()
end

local function changed(reason)
    notify.changed(reason)
    refresh()
end

local function sequence(first, second)
    local list = {}
    for _, e in ipairs(first) do list[#list+1] = e end
    for _, e in ipairs(second) do list[#list+1] = e end
    return {op="seq", effects=list}
end

local function costs(space, slot)
    return effects.evaluate(sequence(space.cost, slot.cost), {
        diamond=SL_DATA.diamond, score_counters=SL_DATA.score_counters, original_cost=true
    })
end

local function resolve(space_id, slot_id, color)
    local space = SL_DATA.spaces[space_id]
    if space and SL_DATA.roles.counters[color] then return space, space.slots[slot_id] end
end

local function affordable(color, deltas)
    for _, id in ipairs(util.keys(deltas)) do
        if deltas[id] < 0 then
            local ok, balance = pcall(counters.read, color, id)
            if ok and balance < -deltas[id] then
                warn(color, "자원 부족 · " .. (SL_DATA.labels[id] or id) .. " " .. balance .. " / " .. -deltas[id])
                return false
            end
        end
    end
    return true
end

function actions.pre(space_id, slot_id, color)
    local space, slot = resolve(space_id, slot_id, color)
    if not slot then return true end
    actions.warnings[color] = ""
    if actions.blocked and actions.blocked(space_id, slot_id) then
        warn(color, "봉쇄된 행동 칸 · " .. (SL_DATA.labels[space_id] or space_id) .. " " .. slot_id)
        return false
    end
    if not affordable(color, costs(space, slot).deltas) then return false end
    local required = 0
    for _, list in ipairs({space.cost, slot.cost}) do
        for _, e in ipairs(list) do
            if e.op == "discard" and not e.up_to and type(e.n) == "number" then required = required + e.n end
        end
    end
    if required > 0 and Player[color].getHandObjects then
        local ok, cards = pcall(Player[color].getHandObjects)
        if ok and type(cards) == "table" and #cards < required then
            warn(color, "손패 부족 · " .. #cards .. " / " .. required)
            return false
        end
    end
    return true
end

local function draw(color, count)
    local roles = SL_DATA.roles
    local zone_ids = roles["zone.deck"]
    local zone = zone_ids and getObjectFromGUID(zone_ids[1])
    local deck
    if zone then
        for _, obj in ipairs(zone.getObjects()) do
            if obj.type == "Deck" or obj.type == "Card" then deck = obj; break end
        end
    else
        local ids = roles["deck.primary"]
        deck = ids and getObjectFromGUID(ids[1])
    end
    assert(deck, "missing draw pile")
    local available = deck.type == "Card" and 1 or deck.getQuantity()
    assert(available >= count, "short draw pile")
    deck.deal(count, color)
end

local function apply(color, result, kind, note, origin)
    local ok, row = pcall(counters.apply_deltas, color, result.deltas, actions.round(), kind, note)
    if not ok then warn(color, "수동 처리 · 카운터 (" .. tostring(row) .. ")"); return end
    local queue = actions.queue(color)
    if result.draws > 0 then
        local dealt = pcall(draw, color, result.draws)
        if not dealt then
            local steps = result.draw_steps or {{effect={op="draw"}, remaining=result.draws}}
            for _, step in ipairs(steps) do table.insert(result.pending, step) end
            warn(color, "수동 드로우 · " .. result.draws)
        end
    end
    for _, item in ipairs(result.pending) do
        item.seq = row.seq
        item.origin = origin or kind
        if SL.board_tools then SL.board_tools.prepare(color, item) end
        table.insert(queue.items, item)
    end
    for _, choice in ipairs(result.choices) do
        choice.seq = row.seq
        choice.origin = origin or kind
        table.insert(queue.choices, choice)
    end
    if #result.unsupported > 0 then warn(color, "수동 처리 · " .. table.concat(result.unsupported, ", ")) end
    local oldest = ledger.tail()[1].seq
    for key in pairs(receipts) do
        if tonumber(key) < oldest then receipts[key] = nil end
    end
    return row
end

actions.apply = apply
actions.warn = warn
actions.changed = changed

function actions.execute(space_id, slot_id, color)
    local space, slot = resolve(space_id, slot_id, color)
    if not slot then return end
    local cost = costs(space, slot)
    if not affordable(color, cost.deltas) then return end
    local reward = effects.evaluate(sequence(space.rewards, slot.rewards), SL_DATA)
    for key, n in pairs(reward.deltas) do cost.deltas[key] = (cost.deltas[key] or 0) + n end
    cost.draws = cost.draws + reward.draws
    local offset = #cost.pending + #cost.choices + #cost.draw_steps
    for _, field in ipairs({"pending", "choices", "draw_steps", "unsupported"}) do
        if field ~= "unsupported" then
            for _, item in ipairs(reward[field]) do item.order = item.order + offset end
        end
        for _, item in ipairs(reward[field]) do table.insert(cost[field], item) end
    end
    local row = apply(color, cost, "action", space_id .. "." .. slot_id, space_id)
    if not row then return end
    changed("action")
    local round = row.round
    if (SL_DATA.hand_floor[round] or 0) > 0 then
        Wait.time(function()
            if actions.round() == round and basic.hand_count(color) == 0 then warn(color, "손패 0장") end
        end, 0.5)
    end
    return row
end

function actions.choose(color, index)
    local choices = actions.queue(color).choices
    local choice = choices[1]
    local option = choice and choice.options[index]
    if not option then return end
    local result = effects.evaluate(option, SL_DATA)
    actions.warnings[color] = ""
    if not affordable(color, result.deltas) then return end
    local row = apply(color, result, "choice", option.op, choice.origin)
    if not row then return end
    receipts[tostring(row.seq)] = util.copy(choice)
    table.remove(choice.options, index)
    choice.pick = choice.pick - 1
    if choice.pick == 0 then table.remove(choices, 1) end
    changed("choice")
    if actions.on_choice then actions.on_choice(color) end
end

function actions.placement(color, index, finish)
    local items = actions.queue(color).items
    local item = items[index]
    if not item then return end
    item.remaining = item.remaining - 1
    if finish or item.remaining == 0 then table.remove(items, index) end
    changed("placement")
end

function actions.undo(color)
    local last = ledger.tail(1)[1]
    if not last or last.color ~= color then return end
    local ok, reason = pcall(counters.undo, 1)
    if not ok then warn(color, "Undo · " .. tostring(reason)); return end
    if SL.board_tools then SL.board_tools.undo(last) end
    local queue = actions.queue(color)
    for _, list in ipairs({queue.items, queue.choices}) do
        for i = #list, 1, -1 do
            if list[i].seq == last.seq then table.remove(list, i) end
        end
    end
    local key = tostring(last.seq)
    local previous = receipts[key]
    if previous then
        if queue.choices[1] and queue.choices[1].seq == previous.seq
            and previous.pick > 1 then table.remove(queue.choices, 1) end
        table.insert(queue.choices, 1, previous)
        receipts[key] = nil
    end
    actions.warnings[color] = ""
    if actions.on_undo then actions.on_undo(last) end
    changed("undo")
end

for event, binding in pairs(SL_DATA.events) do
    SL.on_hook(event, "pre", function(p)
        return actions.pre(binding.space, binding.slot, p.color)
    end)
    SL.on_hook(event, "post", function(p)
        if p.globals and p.globals[SL_DATA.capture] == true then
            actions.execute(binding.space, binding.slot, p.color)
        end
    end)
end

actions.apply, actions.warn, actions.changed = apply, warn, changed
SL.actions = actions
return actions
