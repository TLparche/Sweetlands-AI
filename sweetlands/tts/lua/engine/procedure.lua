local U = sl_require("engine.common")
local F, stage, decision = U.frame, U.stage, U.decision
local M = {}

function M.install_cost(g)
    return math.max(0, g.d.cfg.install_price + g:modifier("automate.diamond_cost"))
end

function M.install_groups(g, i, free)
    local s, cfg, card = g.s, g.d.cfg, g.d.rules.cards[i]
    local groups = {}
    for _, a in ipairs(card.abilities) do if a.trigger == "pass" then return groups end end
    if s.installed[i] >= 0 or (not free and s.diamonds[1] < g:install_cost()) then return groups end
    for j, key in ipairs(g.d.data.groups) do
        if (card.color == cfg.columns[key] or card.color == cfg.wild) and
            U.count(s.installed, j - 1) < cfg.capacity + (s.modifiers["automation.capacity." .. key] or 0) then
            groups[#groups + 1] = key
        end
    end
    return groups
end

function M.advance(g, p)
    local name, a, b = p[1], p[2], p[3]
    local s, d, rounds = g.s, g.d, g.d.rules.rounds
    if name == "begin" then
        s.phase = s.round == 1 and U.contains(rounds.skip_first, "start") and "income" or "start"
        g:push(stage("income"))
    elseif name == "income" then
        s.phase, s.eligible = "income", U.list(s.flipped)
        g:schedule({F("TRIGGER", {"income"}), stage("turn")})
    elseif name == "turn" then
        s.phase, s.eligible = "action", U.list(s.flipped)
        g:push(F("TURN"))
    elseif name == "next" then
        if not s.passed[1] then g:push(stage("turn"))
        elseif s.round == rounds.count and U.contains(rounds.skip_last, "cleanup") then g:push(stage("finish"))
        else
            s.phase = "cleanup"
            g:push(stage("reset"))
            local n = U.sum(s.hand) - rounds.cleanup_keep
            if n > 0 then g:push(F("DISCARD", {}, n, n)) end
        end
    elseif name == "reset" then
        U.fill(s.occupancy, -1)
        U.fill(s.discs, 0)
        U.fill(s.flips_used, false)
        for _, flag in ipairs(d.cfg.round_flags or {}) do s.modifiers[flag] = nil end
        U.fill(s.passed, false)
        if s.round == rounds.count then g:push(stage("finish"))
        else s.round = s.round + 1 g:push(stage("begin")) end
    elseif name == "finish" then
        s.phase = "endgame"
        local score = g:idx("score_kinds", d.cfg.score) - 1
        g:push(stage("terminal"))
        for i = #d.rules.scoring, 1, -1 do
            local rule = d.rules.scoring[i]
            if rule.enabled then
                g:schedule({stage("before_score", i - 1, score), F("ABILITY", {rule}), stage("after_score", i - 1, score)})
            end
        end
    elseif name == "before_score" then s.breakdown[a + 1] = -s.points[b + 1]
    elseif name == "after_score" then s.breakdown[a + 1] = s.breakdown[a + 1] + s.points[b + 1]
    elseif name == "terminal" then s.phase = "terminal"
    elseif name == "played" then
        s.tableau[a + 1] = s.tableau[a + 1] + 1
        g:schedule({F("TRIGGER", {"on:play_card"}), stage("offer_install", a, false)})
        g:card_abilities(a + 1, "immediate")
    elseif name == "offer_install" then
        if #g:install_groups(a + 1, b) > 0 then g:push(decision("install", a, b)) end
    elseif name == "build_space" then g:build_frame(a, b)
    elseif name == "place_building" then g:place_building(a, b)
    elseif name == "card_row" then s.eligible = U.list(s.flipped)
    elseif name == "restore_sites" then s.eligible = U.list(a)
    elseif name == "row_rewards" then
        for _, slot in ipairs(g:row(a).slots) do if slot.id == b then g:effects(slot.rewards) break end end
    elseif name == "rabbit" then
        if U.count(s.rabbits, true) >= #d.cfg.rabbits then
            local rewards = {}
            for _, e in ipairs(d.cfg.rabbit_overflow) do
                rewards[#rewards + 1] = e.op == "points" and g.c.rabbit_points and {op = "points", kind = e.kind, q = g.c.rabbit_points} or e
            end
            g:effects(rewards)
        else
            for h = 1, #s.rabbits do
                if g:target_site(h) then g:push(F("TARGET", {}, 1, a and 0 or 1)) break end
            end
        end
    elseif name == "open_industry" then g:push(a == U.null and decision("industry") or stage("industry", a))
    elseif name == "industry" then
        local frames = {F("TRIGGER", {"on:industry_" .. a, "personal_boards"})}
        for _, entry in ipairs(s.log) do
            if entry[2] == "install." .. a then frames[#frames + 1] = stage("card_bonus", g:idx("cards", entry[3]) - 1) end
        end
        frames[#frames + 1] = F("TRIGGER", {"on:industry_bonus", "tech_tiles"})
        frames[#frames + 1] = stage("industry_end")
        g:schedule(frames)
    elseif name == "card_bonus" then g:card_abilities(a + 1, "on:industry_bonus")
    elseif name == "offer_repeat" then
        if b > 0 and g:can_pay(a.cost) then g:push(decision("repeat", a, b)) end
    elseif name ~= "industry_end" then error("unknown stage " .. name) end
end

return M
