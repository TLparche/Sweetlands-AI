local util = sl_require("core.util")
local json = {null = {}}
local array_marker = {}

function json.array()
    return setmetatable({}, array_marker)
end

local unicode = string.unicode

local function quote_units(s)
    local parts = {}
    for i = 1, #s do
        local n = unicode(s, i)
        if n == 34 then parts[i] = '\\"'
        elseif n == 92 then parts[i] = '\\\\'
        elseif n < 32 or n > 126 then parts[i] = string.format("\\u%04X", n)
        else parts[i] = string.sub(s, i, i) end
    end
    return '"' .. table.concat(parts) .. '"'
end

local function quote(s)
    if unicode then return quote_units(s) end
    local function escape(c)
        if c == '"' or c == '\\' then return '\\' .. c end
        return string.format("\\u%04X", string.byte(c))
    end
    return '"' .. s:gsub('[%z\1-\31\\"]', escape) .. '"'
end

local function encode(value, visiting)
    if value == nil or value == json.null then return "null" end
    local kind = type(value)
    if kind == "boolean" then return tostring(value) end
    if kind == "string" then return quote(value) end
    if kind == "number" then
        assert(util.finite(value), "non-finite number")
        if value == 0 then return "0" end
        if value == math.floor(value) then return string.format("%.0f", value) end
        return string.format("%.14g", value)
    end
    assert(kind == "table" and not visiting[value], "invalid JSON value")
    visiting[value] = true
    local count, maximum, has_string = 0, 0, false
    for k in pairs(value) do
        count = count + 1
        if type(k) == "number" and k >= 1 and k == math.floor(k) then
            maximum = math.max(maximum, k)
        else
            assert(type(k) == "string", "invalid object key")
            has_string = true
        end
    end
    local parts = {}
    local is_array = maximum > 0 or getmetatable(value) == array_marker
    if is_array then
        assert(not has_string and maximum == count, "invalid array keys")
        for i = 1, count do parts[i] = encode(value[i], visiting) end
    else
        for i, k in ipairs(util.keys(value)) do
            parts[i] = quote(k) .. ":" .. encode(value[k], visiting)
        end
    end
    visiting[value] = nil
    local body = table.concat(parts, ",")
    if is_array then return "[" .. body .. "]" end
    return "{" .. body .. "}"
end

function json.encode(value)
    return encode(value, {})
end

function json.encode_ascii(value)
    local encoded = json.encode(value)
    if unicode then return encoded end
    return (encoded:gsub("([\194-\244])([\128-\191]+)", function(first, rest)
        local byte = string.byte(first)
        local size = byte < 224 and 1 or (byte < 240 and 2 or 3)
        assert(#rest == size, "invalid UTF-8")
        local n = byte % (2 ^ (6-size))
        for i = 1, size do n = n * 64 + string.byte(rest, i) % 64 end
        if n <= 65535 then return string.format("\\u%04X", n) end
        n = n - 65536
        return string.format("\\u%04X\\u%04X", 55296 + math.floor(n/1024), 56320 + n%1024)
    end))
end

local escapes = {
    ['"'] = '"', ['\\'] = '\\', ['/'] = '/', b = '\b', f = '\f',
    n = '\n', r = '\r', t = '\t'
}

local function utf_bytes(n)
    if unicode then
        if n < 65536 then return string.char(n) end
        n = n - 65536
        return string.char(55296 + math.floor(n / 1024), 56320 + n % 1024)
    end
    local function tail(v) return 128 + math.floor(v) % 64 end
    if n < 128 then return string.char(n) end
    if n < 2048 then return string.char(192 + math.floor(n / 64), tail(n)) end
    if n < 65536 then
        return string.char(224 + math.floor(n / 4096), tail(n / 64), tail(n))
    end
    return string.char(240 + math.floor(n / 262144), tail(n / 4096), tail(n / 64), tail(n))
end

local function find_special(s, pos)
    if not unicode then return s:find('[%z\1-\31\\"]', pos) end
    for i = pos, #s do
        local n = unicode(s, i)
        if n < 32 or n == 34 or n == 92 then return i end
    end
end

function json.decode(s)
    assert(type(s) == "string", "expected JSON text")
    local pos = 1
    local function skip()
        local _, last = s:find("^[ \t\r\n]*", pos)
        pos = last + 1
    end
    local function take(text)
        if s:sub(pos, pos + #text - 1) ~= text then return false end
        pos = pos + #text
        return true
    end
    local function hex4()
        local digits = s:sub(pos, pos + 3)
        assert(digits:match("^%x%x%x%x$"), "invalid unicode escape")
        pos = pos + 4
        return tonumber(digits, 16)
    end
    local function read_string()
        assert(take('"'), "expected string")
        local parts = {}
        while true do
            local special = find_special(s, pos)
            assert(special, "unterminated string")
            parts[#parts + 1] = s:sub(pos, special - 1)
            pos = special
            if take('"') then return table.concat(parts) end
            assert(take('\\'), "unescaped control character")
            local c = s:sub(pos, pos)
            pos = pos + 1
            if c == "u" then
                local n = hex4()
                if n >= 0xD800 and n <= 0xDBFF then
                    assert(take("\\u"), "missing low surrogate")
                    local low = hex4()
                    assert(low >= 0xDC00 and low <= 0xDFFF, "invalid low surrogate")
                    n = 0x10000 + (n - 0xD800) * 1024 + low - 0xDC00
                else
                    assert(n < 0xDC00 or n > 0xDFFF, "unexpected low surrogate")
                end
                parts[#parts + 1] = utf_bytes(n)
            else
                parts[#parts + 1] = assert(escapes[c], "invalid escape")
            end
        end
    end
    local function read_number()
        local start = pos
        take("-")
        local function digits()
            local _, last = s:find("^%d+", pos)
            assert(last, "expected digits")
            pos = last + 1
        end
        if not take("0") then digits() end
        if take(".") then digits() end
        if take("e") or take("E") then
            if not take("+") then take("-") end
            digits()
        end
        local value = tonumber(s:sub(start, pos - 1))
        assert(util.finite(value), "invalid number")
        return value
    end
    local function read()
        skip()
        if take("null") then return json.null end
        if take("true") then return true end
        if take("false") then return false end
        if s:sub(pos, pos) == '"' then return read_string() end
        if take("[") then
            local result = json.array()
            skip()
            if take("]") then return result end
            repeat
                result[#result + 1] = read()
                skip()
            until not take(",")
            assert(take("]"), "expected array terminator")
            return result
        end
        if take("{") then
            local result = {}
            skip()
            if take("}") then return result end
            repeat
                skip()
                local key = read_string()
                skip()
                assert(take(":"), "expected colon")
                result[key] = read()
                skip()
            until not take(",")
            assert(take("}"), "expected object terminator")
            return result
        end
        return read_number()
    end
    local result = read()
    skip()
    assert(pos > #s, "trailing JSON data")
    return result
end

SL.json = json
return json
