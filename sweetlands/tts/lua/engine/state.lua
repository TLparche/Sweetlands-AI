local U = sl_require("engine.common")
local json = sl_require("core.json")
local M = {}

function M.push(g, frame)
    local stack = g.s.stack
    stack[#stack + 1] = frame
end

function M.schedule(g, frames)
    for i = #frames, 1, -1 do g:push(frames[i]) end
end

function M.effects(g, effects)
    for i = #(effects or {}), 1, -1 do g:push(U.frame("EFFECT", {effects[i]})) end
end

function M.bill(g, costs)
    if costs and #costs > 0 then
        g:push(U.frame("PAID"))
        g:effects(costs)
    end
end

function M.paying(g)
    for _, f in ipairs(g.s.stack) do if f.kind == "PAID" then return true end end
    return false
end

function M.fork(g)
    return setmetatable({d = g.d, c = g.c, s = U.copy(g.s, nil, g.d.refs), rng = g.rng}, getmetatable(g))
end

function M.idx(g, section, id)
    return assert(g.d.ix[section][id], "unknown " .. section) + 1
end

function M.item(g, section, id)
    return g.d.rules[section][g:idx(section, id)]
end

function M.key(g, ...)
    local node = g.d.encode
    for i = 1, select("#", ...) do node = assert(node[select(i, ...)], "unknown action part") end
    assert(node[1], "incomplete action")
    return node[1]
end

function M.init(g, seed, support)
    local d, data, r = g.d, g.d.data, g.d.rules
    assert(type(seed) == "number" and math.abs(seed) < math.huge and seed == math.floor(seed), "integer seed required")
    g.rng = seed % 2147483646 + 1
    local s = {round = 1, phase = "setup", turn = 0, stack = json.array(),
        modifiers = {}, log = json.array()}
    g.s = s
    for key, values in pairs(data.initial) do s[key] = U.list(values) end
    local ci = g:idx("characters", g.c.character or r.characters[1].id)
    local character = r.characters[ci]
    s.characters[1] = ci - 1
    s.boards[1] = g:idx("personal_boards", character.board) - 1
    for k, v in pairs(character.starting_resources) do s.resources[g:idx("resources", k)] = v end
    for k, v in pairs(character.starting_income) do s.income[g:idx("resources", k)] = v end
    s.diamonds[1] = character.starting_diamonds
    local pools = {}
    for i, tile in ipairs(r.support_tiles) do
        if tile.enabled and tile.category then
            local cat = tile.category
            pools[cat] = pools[cat] or {}
            table.insert(pools[cat], i - 1)
        end
    end
    local offset = 0
    local draws = U.copy(r.rounds.support_draws)
    for category, n in pairs(draws) do
        assert(n <= #(pools[category] or {}), "insufficient support tiles")
    end
    for _, group in ipairs(d.cfg.support) do
        for _, category in ipairs(group) do
            offset = offset + 1
            assert((draws[category] or 0) > 0, "insufficient support draws")
            draws[category] = draws[category] - 1
            local pool = pools[category]
            local index
            if support then
                for j, v in ipairs(pool) do if v == support[offset] then index = j end end
                assert(index, "invalid forced support draw")
            else
                index = 1 + math.floor(U.random(g) * #pool)
            end
            s.support_board[offset] = table.remove(pool, index)
        end
    end
    assert(not support or #support == offset, "invalid forced support count")
    g:schedule({U.decision("support"), U.stage("begin")})
end

return M
