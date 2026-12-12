local tiles = sl_require("shell.tiles")
local placement = sl_require("shell.placement")
local passing = sl_require("shell.passing")
local actions = sl_require("shell.actions")
local tools = {undo=passing.undo, render=passing.render}

function tools.prepare(color, item)
    local ok, reason = pcall(placement.prepare, color, item)
    if not ok then actions.warn(color, tostring(reason)) end
end

function tools.save() return {tiles=tiles.save(), passing=passing.save()} end
function tools.restore(saved)
    tiles.restore(saved.tiles or {})
    passing.restore(saved.passing or {})
end

tools.selection = placement.selection

function tools.click(color, command, item)
    if command == "pass" or command == "confirm" then passing.click(color, command == "confirm")
    else
        local ok, reason = pcall(placement.click, color, item, command == "item" and "select" or command)
        if not ok then actions.warn(color,tostring(reason)) end
    end
end

SL.board_tools = tools
return tools
