from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    NonNegativeInt,
    model_validator,
)

Number = int | float


class StateModel(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True, allow_inf_nan=False)


class Hand(StateModel):
    count: NonNegativeInt
    card_ids: list[str] | None


class PlayerMap(StateModel):
    id: str
    side: str


class PlayerState(StateModel):
    character_id: str | None = None
    map: PlayerMap | None = None
    res: dict[str, Number] | None = None
    income: dict[str, Number] | None = None
    diamonds: Number | None = None
    points: dict[str, Number] | None = None
    hand: Hand | None = None
    tableau: list[str] | None = None
    passed: bool | None = None
    map_state: dict[str, JsonValue] | None = None
    tracks: dict[str, JsonValue] | None = None
    buildings: dict[str, JsonValue] | None = None
    awarded: dict[str, JsonValue] | None = None


class Space(StateModel):
    id: str
    slots: dict[str, str | None]


class BlockedSlot(StateModel):
    space: str
    slot: str


class SoloState(StateModel):
    enabled: bool
    cards: list[str] | None = None
    blocked: list[BlockedSlot] | None = None


class TechTile(StateModel):
    id: str
    flipped: bool


class BoardCell(StateModel):
    id: str
    capital: bool
    terrain: str | None = None
    building: str | None = None
    rabbit: bool | None = None
    flipped: bool | None = None


class BoardRoad(StateModel):
    id: str
    guid: str


class BoardSnapshot(StateModel):
    map: str
    side: str
    hexes: list[BoardCell]
    roads: list[BoardRoad]
    flipped: list[str]
    warnings: list[str]


class LedgerEntry(StateModel):
    seq: NonNegativeInt
    round: NonNegativeInt
    color: str
    kind: str
    deltas: dict[str, Number]
    note: str


class StateDump(StateModel):
    schema_id: Literal["sl.tts.state/1"] = Field(alias="schema")
    build_id: str | None
    ruleset_hash: str | None
    seq: NonNegativeInt
    round: NonNegativeInt | None
    phase: str | None
    turn_color: str | None
    turn_order: list[str]
    players: dict[str, PlayerState] | None = None
    spaces: list[Space] | None = None
    solo: SoloState | None = None
    tech_tiles: list[TechTile] | None = None
    board: dict[str, BoardSnapshot] | None = None
    tts_score: dict[str, dict[str, Number]] | None = None
    ledger_tail: list[LedgerEntry] | None = None
    warnings: list[str]
    sections_present: list[str]

    @model_validator(mode="after")
    def check_sections(self) -> Self:
        headers = {
            "schema_id",
            "build_id",
            "ruleset_hash",
            "seq",
            "round",
            "phase",
            "turn_color",
            "turn_order",
            "warnings",
            "sections_present",
        }
        actual = self.model_fields_set - headers
        if set(self.sections_present) != actual or len(self.sections_present) != len(
            actual
        ):
            raise ValueError("상태 섹션 목록이 본문과 다릅니다")
        return self
