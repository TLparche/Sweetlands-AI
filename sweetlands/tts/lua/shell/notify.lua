local state = sl_require("shell.state")
local chain = sl_require("core.chain")
local notify = {}
local timer

function notify.changed(reason)
    state.seq = state.seq + 1
    if timer then Wait.stop(timer) end
    timer = Wait.time(function()
        timer = nil
        sendExternalMessage({type = "state_changed", seq = state.seq, reason = reason})
    end, 0.5)
end

chain("onExternalMessage", function(message)
    if type(message) == "table" and message.type == "ping" then
        sendExternalMessage({type = "pong"})
    end
end)

SL.notify = notify
return notify
