local util = {}

function util.copy(value)
    if type(value) ~= "table" then return value end
    local result = {}
    for k, v in pairs(value) do result[k] = util.copy(v) end
    return setmetatable(result, getmetatable(value))
end

function util.keys(t)
    local keys = {}
    for k in pairs(t) do keys[#keys + 1] = k end
    table.sort(keys)
    return keys
end

function util.finite(n)
    return type(n) == "number" and n == n and n ~= math.huge and n ~= -math.huge
end

return util
