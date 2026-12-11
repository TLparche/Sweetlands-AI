local chain = sl_require("core.chain")
local ledger = sl_require("core.ledger")
local log = sl_require("core.log")
local util = sl_require("core.util")
sl_require("core.hooks")
sl_require("shell.counters")

local function collect(roles, guids)
    if type(roles) == "string" then
        guids[roles] = true
    elseif type(roles) == "table" then
        for _, child in pairs(roles) do collect(child, guids) end
    end
end

local function validate()
    local guids = {}
    collect(SL_DATA.roles, guids)
    for _, guid in ipairs(util.keys(guids)) do
        if not getObjectFromGUID(guid) then log.error("missing GUID: " .. guid) end
    end
end

local owns_save = _G.onSave == nil
chain("onSave", ledger.serialize)
chain("onLoad", function(saved)
    if owns_save and saved and saved ~= "" then
        local ok, err = pcall(ledger.restore, saved)
        if not ok then log.error(err) end
    end
    Wait.frames(function()
        local ok, err = pcall(validate)
        if not ok then log.error(err) end
        broadcastToAll(log.summary(SL_BUILD))
    end, 3)
end)
