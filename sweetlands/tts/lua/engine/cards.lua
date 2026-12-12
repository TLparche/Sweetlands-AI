local U = sl_require("engine.common")
local M = {}

function M.matches(g, i, e)
    return (not e.color or e.color == g.d.rules.cards[i].color) and (not e.icon or g.d.data.icons[i][e.icon])
end

function M.search_next(g, e, left, misses)
    if left > 0 then
        if g.c.card_search == "choose" then
            for i, n in ipairs(g.s.draw_pile) do
                if n > 0 and g:matches(i, e) then g:push(U.decision("search", e, left)) return end
            end
        elseif U.sum(g.s.draw_pile) > #misses then
            g:push(U.frame("PROCEDURE_CHANCE", {"reveal", e, left, misses}))
            return
        end
    end
    g:push(U.frame("PROCEDURE_CHANCE", {"shuffle"}))
end

function M.weights(g, f)
    local s, d, out = g.s, g.d, {}
    if f.kind == "BLOCK_CHANCE" then
        local deck = g:item("solo_decks", f.params[1])
        for _, card in ipairs(deck.cards) do
            if s.block_pile[d.blocks[deck.id][card.id][1]] then
                out[#out + 1] = {g:key("chance_block", deck.id, card.id), 1}
            end
        end
    else
        local shuffle = f.kind == "PROCEDURE_CHANCE" and f.params[1] == "shuffle"
        if shuffle and U.sum(s.draw_pile) == 0 then
            return {{g:key("procedure", "shuffle_empty"), 1}}
        end
        if not shuffle and s.deck_top[1] >= 0 then
            return {{g:key("chance_card", d.rules.cards[s.deck_top[1] + 1].id), 1}}
        end
        local counts = {}
        for _, miss in ipairs(f.params[4] or {}) do counts[miss + 1] = (counts[miss + 1] or 0) + 1 end
        for i, n in ipairs(s.draw_pile) do
            local w = n - (counts[i] or 0)
            if w > 0 then out[#out + 1] = {g:key("chance_card", d.rules.cards[i].id), w} end
        end
    end
    return out
end

function M.take_search(g, p, parts)
    local s = g.s
    if p[1] == "shuffle" then
        s.deck_top[1] = parts[1] == "chance_card" and g:idx("cards", parts[2]) - 1 or -1
        return
    end
    local i, e, left, misses = g:idx("cards", parts[2]), p[2], p[3], U.list(p[4])
    s.deck_top[1] = -1
    if g:matches(i, e) then
        s.draw_pile[i], s.hand[i] = s.draw_pile[i] - 1, s.hand[i] + 1
        left = left - 1
    else misses[#misses + 1] = i - 1 end
    g:search_next(e, left, misses)
end

function M.solo_options(g, p)
    local s, d, name, a, b, c = g.s, g.d, p[1], p[2], p[3], p[4]
    local out = {}
    local function add(...)
        out[#out + 1] = g:key("procedure", ...)
    end
    if name == "search" then
        for i, n in ipairs(s.draw_pile) do if n > 0 and g:matches(i, a) then add("search", d.rules.cards[i].id) end end
    elseif name == "repeat" then add("accept") add("decline")
    elseif name == "ability_order" then for _, e in ipairs(a) do add("ability", tostring(e[1])) end
    elseif name == "mixed" then
        if b > 0 and #g:targets(U.frame("PLACE_TERRAIN", a.terrain.types)) > 0 then add("mixed", "terrain") end
        if c > 0 and #g:targets(U.frame("PLACE_ROAD")) > 0 then add("mixed", "road") end
        if b <= a.terrain.max - a.terrain.min and c <= a.road.max - a.road.min then add("decline") end
    elseif name == "support" then
        for i = 1, #d.cfg.support do if s.tokens[1] ~= i - 1 and s.tokens[2] ~= i - 1 then add("support", tostring(i - 1)) end end
    elseif name == "tech" then
        for i, t in ipairs(d.rules.tech_tiles) do if t.enabled and s.tech_tiles[i] == 0 then add("tech", t.id) end end
    elseif name == "allocate" or name == "industry" then
        for _, group in ipairs(a or d.data.groups) do add("group", group) end
    elseif name == "face" then for _, i in ipairs(g:face_options(b)) do add("face", tostring(i)) end
    elseif name == "row" then for _, slot in ipairs(g:slots_for(a, c)) do add("row", slot.id) end
    elseif name == "marker" then for _, m in ipairs(g:markers(a)) do add("marker", tostring(m)) end
    elseif name == "install" then
        if not b then add("decline") end
        for _, group in ipairs(g:install_groups(a + 1, b)) do add("install", group) end
    elseif name == "from_hand" then
        if U.sum(s.hand) > d.rules.rounds.hand_floor[s.round] then
            for i, n in ipairs(s.hand) do if n > 0 and #g:install_groups(i, true) > 0 then add("from_hand", d.rules.cards[i].id) end end
        end
    else error("unknown decision " .. name) end
    return out
end

function M.choose_solo(g, p, value)
    local s, d, name, a, b, c = g.s, g.d, p[1], p[2], p[3], p[4]
    if name == "search" then
        local i = g:idx("cards", value)
        if s.deck_top[1] == i - 1 then s.deck_top[1] = -1 end
        s.draw_pile[i], s.hand[i] = s.draw_pile[i] - 1, s.hand[i] + 1
        g:search_next(a, b - 1, U.list())
    elseif name == "repeat" then
        if value == "accept" then
            g:schedule({U.frame("EFFECT", {a.effect}), U.stage("offer_repeat", a, b - 1)})
            g:bill(a.cost)
        end
    elseif name == "ability_order" then
        local rest, chosen = {}, nil
        for _, pair in ipairs(a) do
            if pair[1] == tonumber(value) then chosen = pair[2] else rest[#rest + 1] = pair end
        end
        g:push(#rest > 1 and U.decision("ability_order", rest) or U.frame("ABILITY", {rest[1][2]}))
        g:push(U.stage("card_row"))
        g:push(U.frame("ABILITY", {chosen}))
    elseif name == "mixed" then
        if value ~= "decline" then
            local tile = value == "terrain"
            if b + c > 1 then g:push(U.decision("mixed", a, b - (tile and 1 or 0), c - (tile and 0 or 1))) end
            g:push(U.frame(tile and "PLACE_TERRAIN" or "PLACE_ROAD", tile and a.terrain.types or {}, 1, 1))
        end
    elseif name == "support" then
        local i = tonumber(value)
        s.tokens[3], s.tokens[1] = s.tokens[1], i
        local offset = 0
        for j = 1, i do offset = offset + #d.cfg.support[j] end
        U.fill(s.support_tiles, 0)
        for j = 1, #d.cfg.support[i + 1] do
            local k = s.support_board[offset + j] + 1
            s.support_tiles[k] = s.support_tiles[k] + 1
        end
    elseif name == "tech" then
        local i = g:idx("tech_tiles", value)
        s.tech_tiles[i] = 1
        g:queue_abilities(d.rules.tech_tiles[i].abilities, "immediate")
    elseif name == "allocate" then
        local keys = {}
        for _, key in ipairs(b) do if g:item("tracks", key).group == value then keys[#keys + 1] = key end end
        g:push(U.frame("TRACK", keys, c, c))
    elseif name == "industry" then g:push(U.stage("industry", value))
    elseif name == "face" then g:terrain(a, b, tonumber(value))
    elseif name == "row" then
        for _, slot in ipairs(g:slots_for(a, c)) do if slot.id == value then g:construct(a, b, c, slot) break end end
    elseif name == "marker" then g:move_marker(a, tonumber(value))
    elseif name == "from_hand" then
        local i = g:idx("cards", value)
        s.hand[i], s.tableau[i] = s.hand[i] - 1, s.tableau[i] + 1
        g:push(U.decision("install", i - 1, true))
        if g.c.direct_install_is_play then g:push(U.frame("TRIGGER", {"on:play_card"})) end
    elseif name == "install" and value ~= "decline" then
        if not b then s.diamonds[1] = s.diamonds[1] - g:install_cost() end
        for i, group in ipairs(d.data.groups) do if group == value then s.installed[a + 1] = i - 1 end end
        table.insert(s.log, {0, "install." .. value, d.rules.cards[a + 1].id})
    end
end

return M
