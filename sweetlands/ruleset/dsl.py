from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, serialize_by_alias=True)


Id = Annotated[str, Field(min_length=1, pattern=r"^\S+$")]
Text = Annotated[str, Field(min_length=1)]
Natural = Annotated[int, Field(ge=0)]
Positive = Annotated[int, Field(gt=0)]
Trigger = Annotated[
    str, Field(pattern=r"^(immediate|income|pass|endgame|ongoing|on:[^\s:]+)$")
]


def links(section, **kwargs):
    return Field(json_schema_extra={"x-refs": section}, **kwargs)


def unordered(**kwargs):
    return Field(json_schema_extra={"x-unordered": True}, **kwargs)


class Count(Model):
    count: Id = links("selectors")


class Level(Model):
    level: Id = links("tracks")


class Multiply(Model):
    mul: list[Quantity] = unordered(min_length=2, max_length=2)


class Minimum(Model):
    min: list[Quantity] = unordered(min_length=1)


class Maximum(Model):
    max: list[Quantity] = unordered(min_length=1)


class FloorDiv(Model):
    floor_div: Annotated[tuple[Quantity, Positive], Field(strict=False)]


class Subtract(Model):
    sub: Annotated[tuple[Quantity, Quantity], Field(strict=False)]


def _constant(value):
    if isinstance(value, int):
        return value
    if isinstance(value, (Count, Level)):
        return None
    if isinstance(value, Subtract):
        left, right = map(_constant, value.sub)
        return None if left is None or right is None else max(0, left - right)
    if isinstance(value, FloorDiv):
        numerator, divisor = value.floor_div
        n = _constant(numerator)
        return None if n is None else n // divisor
    if isinstance(value, Multiply):
        a, b = map(_constant, value.mul)
        return None if a is None or b is None else a * b
    if isinstance(value, Minimum):
        values = list(map(_constant, value.min))
        return None if None in values else min(values)
    values = list(map(_constant, value.max))
    return None if None in values else max(values)


def _nonnegative(value):
    n = _constant(value)
    if n is not None and n < 0:
        raise ValueError("amount expression evaluates below zero")
    return value


type Quantity = int | Count | Level | Multiply | Minimum | Maximum | FloorDiv | Subtract
type Amount = Annotated[
    Natural | Count | Level | Multiply | Minimum | Maximum | FloorDiv | Subtract,
    AfterValidator(_nonnegative),
]


class Compare(Model):
    test: Literal["compare"]
    left: Quantity
    cmp: Literal["eq", "ne", "lt", "le", "gt", "ge"]
    right: Quantity


class Holding(Model):
    test: Literal["holding"]
    resource: Id = links("resources")
    at_least: Natural


class TrackLevel(Model):
    test: Literal["level"]
    track: Id = links("tracks")
    at_least: Natural


class Round(Model):
    test: Literal["round"]
    number: Positive


class Players(Model):
    test: Literal["players"]
    number: Positive


class Junction(Model):
    test: Literal["all", "any"]
    conditions: list[Condition] = Field(min_length=1)


type Condition = Annotated[
    Compare | Holding | TrackLevel | Round | Players | Junction,
    Field(discriminator="test"),
]


class EffectNode(Model):
    pass


class Resources(EffectNode):
    op: Literal["gain", "pay", "gain_income"]
    res: dict[Id, Amount] = links("resources", min_length=1)


class Points(EffectNode):
    op: Literal["points"]
    kind: Id = links("score_kinds")
    q: Quantity


class Diamond(EffectNode):
    op: Literal["diamond"]
    q: Quantity


class Number(EffectNode):
    op: Literal["draw", "discard", "rabbit"]
    n: Amount
    up_to: bool = False


class Placement(EffectNode):
    min: Natural
    max: Positive

    @model_validator(mode="after")
    def check_bounds(self) -> Self:
        if self.min > self.max:
            raise ValueError("min exceeds max")
        return self


class Terrain(Placement):
    op: Literal["place_terrain"]
    types: list[Id] = Field(
        min_length=1, json_schema_extra={"x-refs": "terrain_types", "x-unordered": True}
    )


class Road(Placement):
    op: Literal["place_road"]


class Build(EffectNode):
    op: Literal["build"]
    max: Positive
    min: Natural | None = None
    kinds: list[Id] = Field(
        min_length=1, json_schema_extra={"x-refs": "buildings", "x-unordered": True}
    )

    @model_validator(mode="after")
    def check_bounds(self) -> Self:
        if self.min is not None and self.min > self.max:
            raise ValueError("min exceeds max")
        return self


class TrackMove(EffectNode):
    op: Literal["track"]
    track: Id = links("tracks")
    steps: Amount
    up_to: bool = False


class Disc(EffectNode):
    op: Literal["take_disc", "return_disc"]


class Collect(EffectNode):
    op: Literal["collect"]
    section: Literal[
        "characters", "tech_tiles", "cards", "support_tiles", "personal_boards"
    ]
    trigger: Trigger


class RevealBlocks(EffectNode):
    op: Literal["reveal_blocks"]
    decks: list[Id] = links("solo_decks", min_length=1)


class MoveSupport(EffectNode):
    op: Literal["move_support"]
    actor: Literal["player", "opponent"]
    destination: Literal["other_open", "vacated"]


class CopySpace(EffectNode):
    op: Literal["copy_space"]
    targets: list[Id] = links("spaces", min_length=1)
    require_open_slot: bool
    require_revealed: bool
    pay_target_cost: bool
    apply_target_modifiers: bool


class Convert(EffectNode):
    op: Literal["convert"]
    from_: Id = links("resources", alias="from")
    to: Id = links("resources")
    rate: Annotated[list[Positive], Field(min_length=2, max_length=2)]


class Sequence(EffectNode):
    op: Literal["seq"]
    effects: Annotated[list[Program], Field(min_length=1)]


class Choice(EffectNode):
    op: Literal["choice"]
    options: Annotated[list[Program], Field(min_length=1)]
    pick: Positive

    @model_validator(mode="after")
    def check_pick(self) -> Self:
        if self.pick > len(self.options):
            raise ValueError("pick exceeds number of options")
        return self


class Repeat(EffectNode):
    model_config = ConfigDict(
        json_schema_extra={
            "oneOf": [
                {
                    "required": ["times"],
                    "properties": {
                        "times": {"not": {"type": "null"}},
                        "per": {"type": "null"},
                    },
                },
                {
                    "required": ["per"],
                    "properties": {
                        "per": {"type": "string"},
                        "times": {"type": "null"},
                    },
                },
            ]
        }
    )
    op: Literal["repeat"]
    times: Amount | None = None
    per: Id | None = links("selectors", default=None)
    effect: Program

    @model_validator(mode="after")
    def check_repetition(self) -> Self:
        if (self.times is None) == (self.per is None):
            raise ValueError("specify exactly one of times and per")
        return self


class Conditional(EffectNode):
    op: Literal["if"]
    cond: Condition
    then: Program
    else_: Program | None = Field(default=None, alias="else")


class Modifier(EffectNode):
    op: Literal["modifier"]
    target: Id
    delta: Quantity


class Manual(EffectNode):
    op: Literal["manual"]
    note_ref: Text


class LowestGroup(Model):
    lowest_total: Literal[True]


class AllocateSteps(EffectNode):
    op: Literal["allocate_steps"]
    tracks: list[Id] = Field(
        min_length=1, json_schema_extra={"x-refs": "tracks", "x-unordered": True}
    )
    group: Id | LowestGroup
    steps: Positive
    unresolved: Manual | None = None


class Acquisition(EffectNode):
    op: Literal["take_tech", "install_card"]


class Industry(EffectNode):
    op: Literal["industry"]
    group: Id | None = None


class ActivateMarker(EffectNode):
    op: Literal["activate_marker"]
    track: Id = links("tracks")


class FirstThen(EffectNode):
    op: Literal["first_then"]
    key: Id
    first: list[Program]
    later: list[Program]


class MixedPlacement(EffectNode):
    op: Literal["mixed_placement"]
    terrain: Terrain
    road: Road


class PayIncome(Resources):
    op: Literal["pay_income"]


class BuildOn(Build):
    op: Literal["build_on"]
    terrain: Id = links("terrain_types")


class OptionalRepeat(EffectNode):
    op: Literal["optional_repeat"]
    max: Amount
    cost: list[Program] = Field(default_factory=list)
    effect: Program


class SearchCards(EffectNode):
    op: Literal["search_cards"]
    n: Positive
    color: Id | None = None
    icon: Id | None = None

    @model_validator(mode="after")
    def require_filter(self) -> Self:
        if not (self.color or self.icon):
            raise ValueError("card search requires a color or icon")
        return self


type Effect = Annotated[
    Resources
    | Points
    | Diamond
    | Number
    | Terrain
    | Road
    | Build
    | TrackMove
    | AllocateSteps
    | Disc
    | Collect
    | RevealBlocks
    | MoveSupport
    | Convert
    | Sequence
    | Choice
    | Repeat
    | Conditional
    | Modifier
    | Manual,
    Field(discriminator="op"),
]


type ProcedureEffect = Annotated[
    Acquisition
    | CopySpace
    | Industry
    | ActivateMarker
    | FirstThen
    | MixedPlacement
    | PayIncome
    | BuildOn
    | OptionalRepeat
    | SearchCards,
    Field(discriminator="op"),
]
type Program = Effect | ProcedureEffect
