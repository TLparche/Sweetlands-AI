local log = sl_require("core.log")
local handlers = {pre = {}, post = {}}

function SL.on_hook(event, phase, fn)
    assert(type(event) == "string" and handlers[phase] and type(fn) == "function",
        "invalid hook")
    local events = handlers[phase]
    events[event] = events[event] or {}
    table.insert(events[event], fn)
end

function SL_hook(params)
    if type(params) ~= "table" then return true end
    local events = handlers[params.phase]
    local list = events and events[params.event]
    if not list then return true end
    local allow = true
    for i = 1, #list do
        local ok, result = pcall(list[i], params)
        if not ok then
            log.error(result)
        elseif params.phase == "pre" and result == false then
            allow = false
        end
    end
    return allow
end

return SL_hook
