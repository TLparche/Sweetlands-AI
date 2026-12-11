local log = {errors = {}, warnings = {}}

local function message(value)
    local ok, text = pcall(tostring, value)
    if ok then return text end
    return "unprintable error"
end

function log.error(value)
    log.errors[#log.errors + 1] = message(value)
end

function log.warn(value)
    log.warnings[#log.warnings + 1] = message(value)
end

function log.summary(build)
    return "[SL] build " .. (build.build_id or "?") .. " ruleset " ..
        string.sub(build.ruleset_hash or "?", 1, 8) .. " errors " .. #log.errors
end

SL.log = log
return log
