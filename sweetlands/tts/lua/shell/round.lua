local actions = sl_require("shell.actions")
local state = sl_require("shell.state")
local income = sl_require("shell.income")
local solo = sl_require("shell.solo")
local tracks = sl_require("shell.tracks")
local round = {}

function round.save()
    return {income=income.history, sources=income.selections, cards=solo.cards,
        solo_override=solo.override, paid=tracks.paid}
end

function round.restore(saved)
    for _, field in ipairs({"income", "sources", "cards", "paid"}) do
        assert(type(saved[field]) == "table", "invalid round history")
    end
    income.history, income.selections = saved.income, saved.sources
    solo.cards, solo.override, tracks.paid = saved.cards, saved.solo_override, saved.paid
end

function actions.on_undo(row)
    if row.kind == "income" then income.undo(row)
    elseif row.kind == "track" then tracks.undo(row) end
end

function round.click(color, command, index, page)
    income.click(color, command, page)
    solo.click(command, index)
end

function round.render(color, page, prefix, set, describe, show)
    income.render(color, page, prefix, set, describe, show)
    solo.render(page, prefix, set, show)
end

state.register("round_tools", round.save)
state.register("solo", function() return solo.snapshot(true) end)
SL.round = round
return round
