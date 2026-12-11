local log = sl_require("core.log")
local unpack_values = table.unpack or unpack

local function pack(...)
    return {n = select("#", ...), ...}
end

local function invoke(fn, ...)
    local result = pack(pcall(fn, ...))
    if not result[1] then
        log.error(result[2])
        return
    end
    return unpack_values(result, 2, result.n)
end

function SL.chain(name, fn)
    local original = _G[name]
    if original == nil then
        _G[name] = function(...) return invoke(fn, ...) end
    else
        assert(type(original) == "function", "event is not callable")
        _G[name] = function(...)
            local result = pack(original(...))
            invoke(fn, ...)
            return unpack_values(result, 1, result.n)
        end
    end
end

return SL.chain
