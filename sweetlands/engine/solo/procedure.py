from collections import Counter
from dataclasses import dataclass

import numpy as np

from sweetlands.engine.procedure import Procedure
from sweetlands.engine.state import Frame

from .spec import SoloState


def stage(name, *args, player=0):
    return Frame("PROCEDURE", player, ((name, *args),))


def decision(name, *args, player=0):
    return Frame("PROCEDURE_CHOICE", player, (name, *args))


@dataclass(frozen=True, slots=True)
class BoardProcedure(Procedure):
    free_limit: int | None = None
    character: str | None = None
    card_effects: str = "apply"
    surcharge_each: bool = False
    pay_bonus_build: bool = False
    cap_city_score: bool = True
    choose_tied_group: bool = True
    include_wild: bool = True
    rabbit_points: int | None = None
    finite_special_supply: bool = False
    special_on_placement: bool = False
    cumulative_industry: bool = True
    connected_ports: bool = True
    pool_final_resources: bool = False
    income_cap: int | None = None
    direct_install_is_play: bool = False
    card_search: str = "choose"
    capital_edges: str = "spokes"

    def __post_init__(self):
        if self.card_search not in ("choose", "reveal"):
            raise ValueError("unknown card search mode")
        if self.capital_edges not in ("spokes", "all"):
            raise ValueError("unknown capital edge mode")
        if any(
            n is not None and n < 0
            for n in (self.free_limit, self.income_cap, self.rabbit_points)
        ):
            raise ValueError("negative solo option")

    def seat_character(self, game, player, key):
        s, spec = game.state, game.spec
        i = spec.index["characters"][key]
        character = game.rules.characters[i]
        s.characters[player] = i
        s.boards[player] = spec.index["personal_boards"][character.board]
        for dest, values in (
            (s.resources, character.starting_resources),
            (s.income, character.starting_income),
        ):
            for k, n in values.items():
                dest[player, spec.index["resources"][k]] = n
        s.diamonds[player] = character.starting_diamonds

    def draw_support(self, game):
        s, spec = game.state, game.spec
        pools = {}
        for category, n in game.rules.rounds.support_draws.items():
            ids = [
                i
                for i, t in enumerate(game.rules.support_tiles)
                if t.enabled and t.category == category
            ]
            pools[category] = iter(s.rng.choice(ids, size=n, replace=False))
        for i, category in enumerate(
            c for group in spec.settings.support for c in group
        ):
            s.support_board[i] = next(pools[category])

    def scoring_frames(self, game, player):
        score = game.spec.index["score_kinds"][game.spec.settings.score]
        for i, rule in enumerate(game.rules.scoring):
            if rule.enabled:
                yield stage("before_score", i, score, player=player)
                yield Frame("ABILITY", player, (rule,))
                yield stage("after_score", i, score, player=player)

    def cleanup_cards(self, game, player):
        n = int(game.state.hand[player].sum()) - game.rules.rounds.cleanup_keep
        if n > 0:
            game.schedule(Frame("DISCARD", player, remaining=n, minimum=n))

    def reset_round(self, game):
        s = game.state
        s.occupancy.fill(-1)
        s.discs.fill(0)
        s.flips_used.fill(False)
        s.passed.fill(False)
        for flags in s.modifiers:
            for flag in game.spec.settings.round_flags or ():
                flags.pop(flag, None)

    def advance(self, game, key, player):
        name, *args = key if isinstance(key, tuple) else (key,)
        if name in ("before_score", "after_score"):
            i, k = args
            row = game.state.board_for(player).breakdown
            points = game.state.points[player, k]
            if name == "before_score":
                row[i] = -points
            else:
                row[i] += points
        else:
            game.continue_solo(name, *args)

    def owned(self, game, player, section):
        if section == "cards" and self.card_effects == "skip":
            return
        yield from super(BoardProcedure, self).owned(game, player, section)

    def options(self, game, frame):
        yield from game.solo_choices(*frame.params)

    def choose(self, game, frame, option):
        game.choose_solo(frame.params, option)

    def special(self, game, p, effect):
        game.special_effect(effect)

    def scores(self, game):
        score = game.spec.index["score_kinds"][game.spec.settings.score]
        return game.scored_state().points[:, score].copy()

    def placement_allowed(self, game, p, kind, site, item):
        s, spec = game.state, game.spec
        if kind == "terrain":
            return (
                s.terrain[p, site] < 0
                and spec.ground[site] == spec.index["terrain_types"][item]
                and any(
                    h in spec.capitals or s.terrain[p, h] >= 0
                    for h in spec.neighbors[site]
                )
                and bool(game.face_options(item))
            )
        if kind == "road":
            if s.roads[p, site]:
                return False
            if site in spec.capital_boundary:
                return self.capital_edges == "all"
            return site in spec.start_edges or any(
                s.roads[p, e] for e in spec.edge_neighbors[site]
            )
        if kind == "build":
            return (
                s.buildings[p, site] < 0
                and (site in spec.capitals or s.board_for(p).eligible[site])
                and all(spec.hexes[h] != site for _, h in game.reserved_builds(p))
            )
        if kind == "target":
            n = int(s.rabbits[p].sum())
            return (
                n < len(spec.settings.rabbits)
                and game.position(spec.settings.food, p)
                >= spec.settings.rabbits[n].position
                and s.buildings[p, site] >= 0
                and not s.rabbits[p, site]
            )
        return False

    def count(self, game, p, selector):
        s, spec = game.state, game.spec
        ix, metric = spec.index, selector.metric
        if (
            selector.terrain
            and metric in ("placed_terrain", "flipped_terrain", "placed_buildings")
            and ix["terrain_types"][selector.terrain] in spec.special_terrain
        ):
            return 0
        match metric:
            case "placed_terrain" | "flipped_terrain":
                terrain = (
                    s.terrain[p, s.board_for(p).flipped]
                    if metric == "flipped_terrain"
                    else s.terrain[p]
                )
                if selector.terrain:
                    return int(
                        np.count_nonzero(
                            terrain == ix["terrain_types"][selector.terrain]
                        )
                    )
                return int(np.count_nonzero(terrain >= 0))
            case "placed_buildings":
                buildings = s.buildings[p]
                if selector.terrain:
                    buildings = buildings[
                        s.terrain[p] == ix["terrain_types"][selector.terrain]
                    ]
                if selector.building:
                    return int(
                        np.count_nonzero(
                            buildings == ix["buildings"][selector.building]
                        )
                    )
                return int(np.count_nonzero(buildings >= 0))
            case "income" | "holding":
                values = s.income if metric == "income" else s.resources
                if (
                    metric == "holding"
                    and self.pool_final_resources
                    and s.phase == "endgame"
                    and selector.resource == spec.settings.money
                ):
                    return int(values[p].sum())
                return int(values[p, ix["resources"][selector.resource]])
            case "score":
                return int(s.points[p, ix["score_kinds"][selector.score]])
            case "diamonds":
                return int(s.diamonds[p])
            case "placed_roads":
                return int(s.roads[p].sum())
            case "placed_rabbits":
                return int(s.rabbits[p].sum())
            case "round_draw":
                return game.rules.rounds.draw[s.round - 1]
            case "active_draw_areas":
                return int(s.board_for(p).active_zones.sum())
            case "track_position":
                return game.position(selector.track, p)
            case "score_band":
                track = game.rules.tracks[ix["tracks"][selector.track]]
                return sum(game.position(selector.track, p) >= n for n in track.bands)
            case "city_components":
                return sum(
                    len({s.buildings[p, h] for h in group}) >= spec.settings.city_kinds
                    for group in game.components(np.flatnonzero(s.buildings[p] >= 0))
                )
            case "connected_ports":
                occupied = set(np.flatnonzero(s.terrain[p] >= 0))
                if self.connected_ports:
                    occupied = set().union(
                        *(
                            c
                            for c in game.components(occupied | spec.capitals)
                            if c & spec.capitals
                        )
                    )
                return sum(not occupied.isdisjoint(port) for port in spec.ports)
            case "cap_city_score":
                return int(self.cap_city_score)
            case "largest_terrain_count":
                counts = Counter(s.terrain[p, s.terrain[p] >= 0])
                return max(
                    (n for t, n in counts.items() if t not in spec.special_terrain),
                    default=0,
                )
            case "all_used_cards":
                if not selector.color and not selector.icon:
                    return int(s.tableau[p].sum())
                colors = {selector.color}
                if self.include_wild and selector.color in spec.settings.columns.values():
                    colors.add(spec.settings.wild)
                return sum(
                    int(s.tableau[p, i])
                    for i in np.flatnonzero(s.tableau[p])
                    if (not selector.color or game.rules.cards[i].color in colors)
                    and (not selector.icon or selector.icon in spec.card_icons[i])
                )
            case "owned_icons":
                return game.owned_icons(p, selector.icon)
            case "automated_cards":
                installed = s.board_for(p).installed
                if not selector.color:
                    return int(np.count_nonzero(installed >= 0))
                return sum(
                    int(np.count_nonzero(installed == i))
                    for i, group in enumerate(spec.groups)
                    if spec.settings.columns[group] == selector.color
                )
            case "smallest_automated_column":
                return min(
                    (
                        np.count_nonzero(s.board_for(p).installed == i)
                        for i in range(len(spec.groups))
                    ),
                    default=0,
                )
            case "minimum_color_step_sum":
                return min(
                    (
                        sum(
                            game.position(t.id, p)
                            for t in game.rules.tracks
                            if t.group == group
                        )
                        for group in spec.groups
                    ),
                    default=0,
                )
            case "event_count":
                return s.modifiers[p].get(selector.flag, 0)
            case "passed_industry_icons" | "industry_points_this_pass":
                value = game.industry_icons(p)
                if not self.cumulative_industry and s.passed[p]:
                    value -= int(s.board_for(p).pass_icons[0])
                return value
            case "satisfied_tower_requirements":
                row = spec.rows[s.boards[p]][selector.building]
                return int(
                    bool(game.available_slots(row, p))
                    and game.condition(p, row.requires)
                    and any(
                        self.placement_allowed(game, p, "build", h, row.building)
                        for h in spec.hexes.values()
                    )
                )
            case _:
                return super(BoardProcedure, self).count(game, p, selector)


@dataclass(frozen=True, slots=True)
class SoloProcedure(BoardProcedure):
    def make_state(self, spec, players, seed):
        if players != 1 or self.card_effects not in ("skip", "apply"):
            raise ValueError("invalid solo configuration")
        return SoloState(spec, players, seed)

    def start(self, game):
        key = self.character or game.rules.characters[0].id
        self.seat_character(game, 0, key)
        self.draw_support(game)
        game.schedule(decision("support"), stage("begin"))

    def advance(self, game, key, player):
        s, rules = game.state, game.rules
        name = key[0] if isinstance(key, tuple) else key
        match name:
            case "begin":
                s.phase = (
                    "income"
                    if s.round == 1 and "start" in rules.rounds.skip_first
                    else "start"
                )
                game.schedule(stage("income"))
            case "income":
                s.phase = "income"
                s.personal.eligible[:] = s.personal.flipped
                game.schedule(Frame("TRIGGER", 0, ("income",)), stage("turn"))
            case "turn":
                s.phase = "action"
                s.personal.eligible[:] = s.personal.flipped
                game.schedule(Frame("TURN", 0))
            case "next":
                if not s.passed[0]:
                    game.schedule(stage("turn"))
                elif (
                    s.round == rules.rounds.count
                    and "cleanup" in rules.rounds.skip_last
                ):
                    game.schedule(stage("finish"))
                else:
                    s.phase = "cleanup"
                    game.schedule(stage("reset"))
                    self.cleanup_cards(game, player)
            case "reset":
                self.reset_round(game)
                if s.round == rules.rounds.count:
                    game.schedule(stage("finish"))
                else:
                    s.round += 1
                    game.schedule(stage("begin"))
            case "finish":
                game.schedule(*self.scoring_frames(game, player), stage("terminal"))
                s.phase = "endgame"
            case "terminal":
                s.phase = "terminal"
            case _:
                super(SoloProcedure, self).advance(game, key, player)
