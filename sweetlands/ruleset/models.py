from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from .dsl import (
    Condition,
    Effect,
    Id,
    Model,
    Natural,
    Positive,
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


class Meta(Item):
    version: Id
    players: list[Positive] = unordered(min_length=1)
    color_tags: dict[Id, Id] = Field(default_factory=dict)
    icon_tags: dict[Id, list[Id]] = Field(
        default_factory=dict, json_schema_extra={"x-unordered-values": True}
    )


class Selector(Item):
    metric: Id
    resource: Id | None = links("resources", default=None)
    track: Id | None = links("tracks", default=None)
    score: Id | None = links("score_kinds", default=None)
    building: Id | None = links("buildings", default=None)
    space: Id | None = links("spaces", default=None)
    card: Id | None = links("cards", default=None)


class Ability(Model):
    trigger: Trigger
    effect: Effect
    cond: Condition | None = None
    requires_building: Id | None = links("buildings", default=None)
    review: Review | None = None


class Slot(Item):
    cost: list[Effect]
    rewards: list[Effect] = Field(default_factory=list)


class Space(Item):
    slots: list[Slot] = Field(min_length=1)
    cost: list[Effect] = Field(default_factory=list)
    rewards: list[Effect]
    opens_round: Positive | None = None


class Building(Item):
    category: Id
    supply: Positive | None = None
    cost: list[Effect] | None = None
    abilities: list[Ability] = Field(default_factory=list)


class TrackLevel(Item):
    position: Natural
    rewards: list[Effect]


class Track(Item):
    group: Id | None = None
    levels: list[TrackLevel] = unordered()
    overflow: list[Effect] = Field(default_factory=list)
    final_entry_cost: list[Effect] = Field(default_factory=list)


class BoardRow(Item):
    building: Id = links("buildings")
    pick: Literal["ordered", "any"] = "ordered"
    slots: list[Slot]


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


class Card(Tile):
    card_id: Id = Field(alias="CardID")
    color: Id
    icons: list[Id] = unordered()
    cost: list[Effect]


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
    bonus: list[Effect] = Field(default_factory=list)


class MapSide(Item):
    hexes: list[Hex] = unordered()


class Map(Item):
    sides: list[MapSide] = unordered(min_length=1)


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
    effect: Effect
    cond: Condition | None = None
    enabled: bool = True


class Ruleset(Model):
    meta: Meta
    resources: list[Item] = unordered(min_length=1)
    score_kinds: list[Item] = unordered(min_length=1)
    terrain_types: list[Item] = unordered(default_factory=list)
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
    milestones: list[Tile] = unordered(default_factory=list)
    final_tiles: list[Tile] = unordered(default_factory=list)
    rounds: Rounds
    income: list[Rule] = Field(default_factory=list)
    passing: list[Rule] = Field(default_factory=list)
    conversions: list[Rule] = unordered(default_factory=list)
    scoring: list[Rule] = Field(default_factory=list)
