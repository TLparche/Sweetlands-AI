from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from .dsl import (
    Condition,
    Id,
    Model,
    Natural,
    Positive,
    Program,
    Quantity,
    Text,
    Trigger,
    links,
    unordered,
)


class Review(Model):
    status: Literal["draft", "reviewed", "disputed"]
    source: Text
    note: str = ""
    pending: list[Id] = unordered(default_factory=list)


class Item(Model):
    id: Id
    label: Text | None = None
    review: Review | None = None


class IconCorrection(Model):
    inventory: list[Id] = unordered()
    printed: list[Id] = unordered()


PlayerCount = Annotated[int, Field(ge=1, le=4)]


class Meta(Item):
    version: Id
    players: list[PlayerCount] = unordered(min_length=1)
    color_tags: dict[Id, Id] = Field(default_factory=dict)
    icon_tags: dict[Id, list[Id]] = Field(
        default_factory=dict, json_schema_extra={"x-unordered-values": True}
    )
    icon_corrections: dict[Id, IconCorrection] | None = None


class Selector(Item):
    metric: Id
    resource: Id | None = links("resources", default=None)
    track: Id | None = links("tracks", default=None)
    score: Id | None = links("score_kinds", default=None)
    building: Id | None = links("buildings", default=None)
    space: Id | None = links("spaces", default=None)
    card: Id | None = links("cards", default=None)
    terrain: Id | None = links("terrain_types", default=None)
    color: Id | None = None
    icon: Id | None = None
    flag: Id | None = None


class Ability(Model):
    trigger: Trigger
    effect: Program
    cond: Condition | None = None
    requires_building: Id | None = links("buildings", default=None)
    review: Review | None = None


class Slot(Item):
    cost: list[Program]
    rewards: list[Program] = Field(default_factory=list)


class Space(Item):
    slots: list[Slot] = Field(min_length=1)
    cost: list[Program] = Field(default_factory=list)
    rewards: list[Program]
    opens_round: Positive | None = None
    build_surcharge: dict[Id, Positive] | None = links("resources", default=None)


class Building(Item):
    category: Id
    supply: Positive | None = None
    cost: list[Program] | None = None
    abilities: list[Ability] = Field(default_factory=list)
    row_cost: Literal[True] | None = None


class TrackLevel(Item):
    position: Natural
    rewards: list[Program]
    marker: Natural | None = None
    gate: Condition | None = None
    icons: Positive | None = None


class Track(Item):
    group: Id | None = None
    levels: list[TrackLevel] = unordered()
    overflow: list[Program] = Field(default_factory=list)
    final_entry_cost: list[Program] = Field(default_factory=list)
    bands: list[Natural] | None = None


class BoardRow(Item):
    building: Id = links("buildings")
    pick: Literal["ordered", "any"] = "ordered"
    slots: list[Slot]
    requires: Condition | None = None


class Board(Item):
    rows: list[BoardRow] = unordered()
    abilities: list[Ability] = Field(default_factory=list)


class Character(Item):
    board: Id = links("personal_boards")
    starting_resources: dict[Id, Natural] = links("resources")
    starting_income: dict[Id, Natural] = links("resources")
    starting_diamonds: Natural
    icons: list[Id] = unordered(default_factory=list)
    abilities: list[Ability]


class Tile(Item):
    abilities: list[Ability]
    category: Id | None = None
    enabled: bool = True


class MilestoneFace(Item):
    opposite: Id = links("milestones")
    condition: Condition
    vp: Positive


class FinalTile(Item):
    metric: Quantity
    neutral: Natural
    rank_vp: tuple[Positive, Positive]


class PlayerSetup(Item):
    players: PlayerCount
    support_draws: dict[Id, Natural]
    support: list[list[Id]] = Field(min_length=1)
    boards: list[Id] = links("imitation_boards")
    milestone_draws: Natural
    final_draws: Natural
    solo_decks: bool


class ImitationBoard(Item):
    spaces: list[Id] = links("spaces", min_length=1)


class TurnOrder(Item):
    kind: Literal["turn_order"]
    starting_criterion: Id
    direction: Literal["clockwise", "counterclockwise"]
    next_starter: Literal["first_pass", "retain"]
    use_pass_order: bool
    variant_from_round: Positive
    skip_passed: bool


class PersonalSetup(Item):
    kind: Literal["personal_setup"]
    start: Literal["right_of_starter", "starter"]
    direction: Literal["clockwise", "counterclockwise"]
    picks: list[Literal["character", "map"]] = Field(min_length=1)


class SupportPlacement(Item):
    kind: Literal["support_placement"]
    initial_order: Literal["personal_setup", "turn_order"]
    initial_slot: Literal["open"]
    pass_order: Literal["as_players_pass"]
    destination: Literal["other_open"]
    move_after_rewards: bool


class TrackRace(Item):
    kind: Literal["track_race"]
    tracks: list[Id] = links("tracks", min_length=1)
    final_reward_scope: Literal["first_player_per_track", "each_player"]
    later_pay_entry: bool


class MilestoneClaims(Item):
    kind: Literal["milestone_claims"]
    draw: Literal["random_tiles_random_faces"]
    timing: Literal["before_or_after_main"]
    repeatable: bool
    remove_remaining_after: Positive
    claim_counter: Literal["table", "player"]
    score_at: Literal["endgame"]


class FinalRanking(Item):
    kind: Literal["final_ranking"]
    draw: Literal["random_without_replacement"]
    order: Literal["highest_first"]
    ties: Literal["competition", "dense"]
    neutral_ties: Literal["shared", "neutral_first", "player_first"]
    neutral_scores: bool
    victory_tiebreak: Quantity
    share_victory_if_tied: bool


type MultiplayerPolicy = Annotated[
    TurnOrder
    | PersonalSetup
    | SupportPlacement
    | TrackRace
    | MilestoneClaims
    | FinalRanking,
    Field(discriminator="kind"),
]


class Card(Tile):
    card_id: Id = Field(alias="CardID")
    color: Id
    icons: list[Id] = unordered()
    cost: list[Program]


class Block(Model):
    space: Id = links("spaces")
    slot: Id


class SoloCard(Item):
    blocks: list[Block] = unordered(min_length=1)


class SoloDeck(Item):
    cards: list[SoloCard] = unordered(min_length=1)


class Hex(Item):
    x: int
    y: int
    terrain: Id = links("terrain_types")
    bonus: list[Program] = Field(default_factory=list)


class TerrainType(Item):
    special: bool | None = None


class MapSide(Item):
    hexes: list[Hex] = unordered()
    geometry_id: Id | None = None
    capitals: list[tuple[int, int]] | None = None
    capital_rewards: list[Program] | None = None
    draw_zones: list[tuple[int, int]] | None = None
    ports: list[list[Id]] | None = None


class Map(Item):
    sides: list[MapSide] = unordered(min_length=1)


class TileFace(Model):
    terrain: Id = links("terrain_types")
    rewards: list[Program]
    supply: Positive | None = None


class RabbitSlot(Model):
    position: Natural
    rewards: list[Program]


class CardPrice(Model):
    base: Natural
    icon: Id
    discount: Positive


class SoloRules(Model):
    score: Id = links("score_kinds")
    money: Id = links("resources")
    wood: Id = links("resources")
    iron: Id = links("resources")
    food: Id = links("tracks")
    industry: Id = links("tracks")
    columns: dict[Id, Id]
    wild: Id
    capacity: Positive
    install_price: Natural
    prices: dict[Id, CardPrice] = links("cards")
    faces: list[TileFace]
    rabbits: list[RabbitSlot]
    rabbit_overflow: list[Program]
    support: list[list[Id]]
    city_kinds: Positive
    round_flags: list[Id] | None = unordered(default=None)


class Rounds(Item):
    count: Positive
    draw: list[Natural]
    hand_floor: list[Natural]
    cleanup_keep: Natural
    phases: list[Id] = Field(min_length=1)
    skip_first: list[Id] = unordered(default_factory=list)
    skip_last: list[Id] = unordered(default_factory=list)
    slot_policy: Literal["first_open", "any_open"]
    personal_disc_waives_hand_cost: bool
    reveals: dict[Positive, Natural] = Field(default_factory=dict)
    solo_thresholds_exclusive: list[Natural] = unordered(default_factory=list)
    support_draws: dict[Id, Natural] = Field(default_factory=dict)
    solo: SoloRules | None = None

    @model_validator(mode="after")
    def check_schedule(self) -> Self:
        if len(self.draw) != self.count or len(self.hand_floor) != self.count:
            raise ValueError("draw and hand_floor must have one value per round")
        if len(set(self.phases)) != len(self.phases):
            raise ValueError("duplicate phase")
        if set(self.skip_first + self.skip_last) - set(self.phases):
            raise ValueError("unknown skipped phase")
        if any(n > self.count for n in self.reveals):
            raise ValueError("reveal is outside the schedule")
        return self


class Rule(Item):
    trigger: Trigger
    effect: Program
    cond: Condition | None = None
    enabled: bool = True
    cost: list[Program] | None = None


class Ruleset(Model):
    meta: Meta
    resources: list[Item] = unordered(min_length=1)
    score_kinds: list[Item] = unordered(min_length=1)
    terrain_types: list[TerrainType] = unordered(default_factory=list)
    selectors: list[Selector] = unordered(default_factory=list)
    spaces: list[Space] = unordered(min_length=1)
    buildings: list[Building] = unordered(default_factory=list)
    tracks: list[Track] = unordered(default_factory=list)
    personal_boards: list[Board] = unordered(default_factory=list)
    characters: list[Character] = unordered(default_factory=list)
    tech_tiles: list[Tile] = unordered(default_factory=list)
    cards: list[Card] = unordered(default_factory=list)
    support_tiles: list[Tile] = unordered(default_factory=list)
    solo_decks: list[SoloDeck] = unordered(default_factory=list)
    maps: list[Map] = unordered(default_factory=list)
    milestones: list[MilestoneFace | Tile] = unordered(default_factory=list)
    final_tiles: list[FinalTile | Tile] = unordered(default_factory=list)
    rounds: Rounds
    income: list[Rule] = Field(default_factory=list)
    passing: list[Rule] = Field(default_factory=list)
    conversions: list[Rule] = unordered(default_factory=list)
    scoring: list[Rule] = Field(default_factory=list)
    setup_by_players: list[PlayerSetup] | None = unordered(default=None)
    imitation_boards: list[ImitationBoard] | None = unordered(default=None)
    multiplayer: list[MultiplayerPolicy] | None = unordered(default=None)

    @field_validator(
        "setup_by_players", "imitation_boards", "multiplayer", mode="before"
    )
    @classmethod
    def omit_empty_modules(cls, value):
        return None if value == [] else value
