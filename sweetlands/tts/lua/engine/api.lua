local U = sl_require("engine.common")
local G, api = {}, {}
for _, module in ipairs({"state","values","board","payment","effects","procedure","cards","actions","flow"}) do
    for name, fn in pairs(sl_require("engine." .. module)) do G[name] = fn end
end
G.__index = G

local function game(data, config)
    local d = U.compile(data)
    assert(U.contains(d.rules.meta.players, 1), "unsupported player count")
    local c = U.copy(data.defaults)
    for k, v in pairs(config or {}) do
        assert(U.contains(data.options, k), "unknown solo option")
        if v == U.null then c[k] = nil else c[k] = v end
    end
    assert(c.card_effects == "apply" or c.card_effects == "skip", "unknown effect policy")
    assert(c.card_search == "choose" or c.card_search == "reveal", "unknown search policy")
    assert(c.capital_edges == "spokes" or c.capital_edges == "all", "unknown capital edge mode")
    for _, k in ipairs({"free_limit","income_cap","rabbit_points"}) do
        assert(not c[k] or c[k] >= 0, "negative solo option")
    end
    return setmetatable({d = d, c = c}, G)
end

function api.new(data, config, seed, support_board)
    local g = game(data, config)
    g:init(seed or 0, support_board)
    g:pump()
    return g
end

api.actor = G.actor

function api.legal(g)
    return U.list(g:legal_keys())
end

function api.apply(g, key)
    g:legal_keys()
    assert(g.allowed[key], "illegal action")
    local probe = g:fork()
    probe:take(key)
    probe:pump()
    assert(probe:continuation(), "no feasible continuation")
    g.s, g.keys, g.allowed = probe.s, nil, nil
end

function api.chance(g)
    assert(g:actor() == "chance", "expected chance")
    return g:weights(g.s.stack[#g.s.stack])
end

function api.apply_chance(g, key)
    assert(g:actor() == "chance", "expected chance")
    api.apply(g, key)
end

function api.resolve_chance(g)
    local weights, total = api.chance(g), 0
    for _, pair in ipairs(weights) do total = total + pair[2] end
    assert(total > 0, "empty chance distribution")
    local previous = g.rng
    local value = U.random(g) * total
    for _, pair in ipairs(weights) do
        value = value - pair[2]
        if value < 0 then
            local ok, err = pcall(api.apply_chance, g, pair[1])
            if not ok then g.rng = previous error(err, 0) end
            return pair[1]
        end
    end
end

local function scored(g)
    if g.s.phase == "terminal" then return g.s end
    local p = g:fork()
    p.s.stack = U.list()
    U.fill(p.s.breakdown, 0)
    p.s.points[g:idx("score_kinds", g.d.cfg.score)] = 0
    p:push(U.stage("finish"))
    p:pump()
    assert(not p:actor(), "score preview requires a decision")
    return p.s
end

function api.scores(g)
    return {scored(g).points[g:idx("score_kinds", g.d.cfg.score)]}
end

function api.breakdown(g)
    local s, out = scored(g), {}
    for i, rule in ipairs(g.d.rules.scoring) do out[rule.id] = s.breakdown[i] end
    return out
end

function api.view(g, viewer)
    assert(viewer == nil or viewer == 0, "unknown viewer")
    local f = g.s.stack[#g.s.stack]
    local options, warnings = api.legal(g), U.list()
    if f and #options == 0 then warnings[1] = "no_legal_actions" end
    return {kind = f and f.kind or "terminal", remaining = f and f.remaining or 0,
        minimum = f and f.minimum or 0, decision = f and f.kind == "PROCEDURE_CHOICE" and f.params[1] or nil,
        options = options, warnings = warnings}
end

function api.digest(g)
    return U.copy(g.s, "digest", g.d.refs)
end

function api.snapshot(g)
    return {version = 1, signature = g.d.data.signature, config = U.copy(g.c),
        rng = g.rng, state = U.copy(g.s, "snapshot", g.d.refs)}
end

function api.restore(data, snap)
    assert(snap.version == 1 and snap.signature == data.signature, "incompatible engine snapshot")
    local g = game(data, snap.config)
    g.s, g.rng = U.copy(snap.state, "thaw", g.d.refs), snap.rng
    return g
end

return api
