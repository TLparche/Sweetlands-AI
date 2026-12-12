local chain = sl_require("core.chain")
local ledger = sl_require("core.ledger")
local log = sl_require("core.log")
local util = sl_require("core.util")
sl_require("core.hooks")
sl_require("shell.counters")
local actions, hud
if SL_DATA.events then
    actions = sl_require("shell.actions")
    if SL_DATA.discard and SL_DATA.discard_face ~= "keep" then sl_require("shell.discard") end
    if SL_DATA.round_tools then sl_require("shell.round") end
    hud = sl_require("shell.hud")
    if SL_DATA.board then sl_require("shell.board_tools") end
    if SL_DATA.dump then sl_require("shell.state_position") end
end

local function collect(roles, guids)
    if type(roles) == "string" then
        guids[roles] = true
    elseif type(roles) == "table" then
        for _, child in pairs(roles) do collect(child, guids) end
    end
end

local function validate()
    local guids = {}
    if actions then
        local roles = SL_DATA.roles
        collect(roles.counters, guids)
        collect(roles["marker.round"], guids)
        collect(roles["zone.hand"], guids)
        collect(roles["zone.deck"], guids)
    else
        collect(SL_DATA.roles, guids)
    end
    for _, guid in ipairs(util.keys(guids)) do
        if not getObjectFromGUID(guid) then log.error("missing GUID: " .. guid) end
    end
end

local owns_save = _G.onSave == nil
local json = sl_require("core.json")
chain("onSave", function()
    local saved = ledger.serialize()
    if not actions then return saved end
    local record = json.decode(saved)
    record.actions = actions.save()
    if SL.round then record.round_tools = SL.round.save() end
    if SL.board_tools then record.board = SL.board_tools.save() end
    return json.encode(record)
end)
chain("onLoad", function(saved)
    if owns_save and saved and saved ~= "" then
        local ok, err = pcall(function()
            ledger.restore(saved)
            local record = actions and json.decode(saved)
            if record and record.actions then actions.restore(record.actions) end
            if record and record.round_tools and SL.round then SL.round.restore(record.round_tools) end
            if record and record.board and SL.board_tools then SL.board_tools.restore(record.board) end
        end)
        if not ok then log.error(err) end
    end
    Wait.frames(function()
        local ok, err = pcall(validate)
        if not ok then log.error(err) end
        if hud then
            ok, err = pcall(hud.start)
            if not ok then log.error(err) end
        end
        broadcastToAll(log.summary(SL_BUILD))
    end, 3)
end)
