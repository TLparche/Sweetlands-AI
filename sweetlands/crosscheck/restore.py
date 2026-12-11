from collections import Counter

import numpy as np

from sweetlands.engine.solo import SoloGame
from sweetlands.engine.solo.procedure import decision, stage
from sweetlands.engine.state import Frame
from sweetlands.ruleset.dsl import Count
from sweetlands.tts.state_schema import DumpBindings, Position, StateDump


class RestoredGame(SoloGame):
    __slots__ = (
        "assumptions",
        "bindings",
        "color",
        "dealt_round",
        "hidden_hand",
        "opponent",
    )

    def clone(self):
        other = super().clone()
        for key in self.__slots__:
            setattr(other, key, getattr(self, key))
        other.assumptions = self.assumptions.copy()
        return other

    def _options(self, frame):
        if frame.kind == "SNAPSHOT":
            yield ("stop",)
        else:
            yield from super()._options(frame)

    def reveals(self):
        prefix = f"revealed.{self.state.round}."
        return {
            kind.removeprefix(prefix): card
            for _, kind, card in self.state.log
            if kind.startswith(prefix)
        }

    def _take(self, key):
        super()._take(key)
        if key[0] == "chance_block":
            self.state.log.append((0, f"revealed.{self.state.round}.{key[1]}", key[2]))

    def execute(self, p, e):
        if e.op == "reveal_blocks":
            drawn = self.reveals()
            self.schedule(
                *(Frame("REVEAL", p, (deck,)) for deck in e.decks if deck not in drawn)
            )
        elif (
            e.op == "draw"
            and self.state.phase == "income"
            and self.state.round == self.dealt_round
            and isinstance(e.n, Count)
            and self.rules.selectors[self.spec.index["selectors"][e.n.count]].metric
            in {"round_draw", "active_draw_areas"}
        ):
            return
        else:
            super().execute(p, e)


def choose_color(dump, color=None):
    players = dump.players or {}
    candidates = [color] if color else dump.seated
    if candidates is None:
        candidates = [dump.turn_color] if dump.turn_color else list(players)
    if len(candidates) != 1:
        raise ValueError("교차검증할 착석 색 하나가 필요합니다")
    for name in players:
        if name.casefold() == candidates[0].casefold():
            return name
    raise ValueError("덤프에서 해당 플레이어를 찾을 수 없습니다")


def integral(value):
    if int(value) != value:
        raise ValueError("정수 카운터가 필요합니다")
    return int(value)


def restore_board(game, board):
    s, spec, bindings = game.state, game.spec, game.bindings
    if board is None:
        game.assumptions.append("영지 보드 누락 · 빈 보드로 결정화")
        return
    if (board.map, board.side) != (game.rules.maps[0].id, spec.side.id):
        raise ValueError("덤프와 규칙의 지도 또는 면이 다릅니다")
    for cell in board.hexes:
        key = bindings.capitals.get(cell.id, cell.id)
        if key not in spec.hexes:
            game.assumptions.append(f"판독 불가 위치 제외 · {cell.id}")
            continue
        h = spec.hexes[key]
        if cell.terrain:
            s.terrain[0, h] = spec.index["terrain_types"][cell.terrain]
            faces = spec.faces[cell.terrain]
            face = bindings.faces.get(cell.reward)
            if face not in faces:
                available = game.face_options(cell.terrain)
                face = (available or faces)[0]
                if len(faces) > 1:
                    game.assumptions.append(f"{cell.id} 지형 면을 남은 공급에서 결정화")
            s.face[h] = face
        if cell.building:
            s.buildings[0, h] = spec.index["buildings"][cell.building]
        s.rabbits[0, h] = bool(cell.rabbit)
        s.flipped[h] = (
            cell.id in board.flipped if cell.flipped is None else cell.flipped
        )
    for road in board.roads:
        if road.id in spec.edges:
            s.roads[0, spec.edges[road.id]] = True
        else:
            game.assumptions.append(f"판독 불가 도로 제외 · {road.id}")
    s.eligible[:] = s.flipped
    for i, (cells, edges) in enumerate(spec.draw_zones):
        s.active_zones[i] = any(s.face[h] >= 0 for h in cells) and any(
            s.roads[0, e] for e in edges
        )


def restore_cards(game, hand, tableau, installed):
    s, spec = game.state, game.spec
    used = Counter(tableau or [])
    for group, ids in (installed or {}).items():
        for key in ids:
            i = spec.index["cards"][key]
            if s.installed[i] >= 0:
                raise ValueError(f"카드 설치 중복 · {key}")
            s.installed[i] = spec.groups.index(group)
            s.log.append((0, "install." + group, key))
            used[key] = max(1, used[key])
    for key, n in used.items():
        s.tableau[0, spec.index["cards"][key]] = n
    s.draw_pile -= s.tableau[0]
    game.hidden_hand = hand is None or hand.card_ids is None
    if hand is None:
        game.assumptions.append("손패 장수 누락 · 빈 손패로 결정화")
    elif game.hidden_hand:
        available = np.flatnonzero(s.draw_pile > 0)
        if hand.count > len(available):
            raise ValueError("손패가 남은 카드 수를 초과합니다")
        s.hand[0, s.rng.choice(available, size=hand.count, replace=False)] = 1
        game.assumptions.append("가려진 손패 · 공개 카드를 뺀 덱에서 비복원 결정화")
    else:
        if hand.count != len(hand.card_ids):
            raise ValueError("손패 장수와 공개한 카드 수가 다릅니다")
        for key in hand.card_ids:
            s.hand[0, spec.index["cards"][key]] += 1
    s.draw_pile -= s.hand[0]
    if np.any(s.draw_pile < 0):
        raise ValueError("손패·사용 카드가 카드 공급과 다릅니다")
    if tableau is None or installed is None:
        game.assumptions.append("미관측 사용 카드·자동화 열은 비어 있다고 가정")
    game.assumptions.append("버린 더미 미관측 · 남은 카드는 드로우 기회 풀에 배정")


def restore_support(game, support):
    s, spec = game.state, game.spec
    game.opponent = None
    layout = spec.settings.support
    if support and any(support.tiles):
        pool = {i for i, t in enumerate(game.rules.support_tiles) if t.enabled}
        chosen = {}
        offsets = [category for column in layout for category in column]
        if len(support.tiles) != len(layout):
            raise ValueError("지원 보드 열 수가 규칙과 다릅니다")
        start = 0
        for categories, observed in zip(layout, support.tiles, strict=True):
            remaining = list(range(start, start + len(categories)))
            for key in observed:
                i = spec.index["support_tiles"][key]
                index = next(
                    (
                        j
                        for j in remaining
                        if offsets[j] == game.rules.support_tiles[i].category
                    ),
                    None,
                )
                if index is None or i not in pool:
                    raise ValueError("지원 타일 배치가 규칙과 다릅니다")
                remaining.remove(index)
                pool.remove(i)
                chosen[index] = i
            start += len(categories)
        for j, category in enumerate(offsets):
            if j not in chosen:
                candidates = sorted(
                    i for i in pool if game.rules.support_tiles[i].category == category
                )
                chosen[j] = int(s.rng.choice(candidates))
                pool.remove(chosen[j])
        if sum(map(len, support.tiles)) != len(chosen):
            game.assumptions.append("빈 지원 타일 칸 · 남은 같은 종류에서 결정화")
        s.support_board[:] = [chosen[j] for j in range(len(offsets))]
    else:
        game.assumptions.append("지원 타일 배열 누락 · 규칙의 초기 추첨으로 결정화")
    tokens = support.tokens if support else {}
    others = [k for k, v in tokens.items() if k != game.color and v >= 0]
    if len(others) > 1 or any(v < -1 or v >= len(layout) for v in tokens.values()):
        raise ValueError("1인 지원 토큰 위치를 판별할 수 없습니다")
    game.opponent = next(iter(others), None)
    s.tokens[:2] = [tokens.get(game.color, -1), tokens.get(game.opponent, -1)]
    current = int(s.tokens[0])
    if current >= 0:
        offset = sum(map(len, layout[:current]))
        for i in s.support_board[offset : offset + len(layout[current])]:
            s.support_tiles[0, i] += 1
    if game.color not in tokens:
        game.assumptions.append("지원 토큰 미관측 · 보드 밖에서 시작")


def restore_slots(game, dump):
    s, spec = game.state, game.spec
    for space in dump.spaces or []:
        for slot, owner in space.slots.items():
            if owner is not None:
                s.occupancy[spec.slot_index[space.id, slot]] = 0
    if not dump.spaces:
        game.assumptions.append("행동칸 미관측 · 현재 라운드 원장 기록으로 점유 추정")
        for entry in dump.ledger_tail or []:
            key = tuple(entry.note.rsplit(".", 1))
            if (
                entry.round == s.round
                and entry.kind == "action"
                and key in spec.slot_index
            ):
                s.occupancy[spec.slot_index[key]] = 0
    for block in (dump.solo.blocked or []) if dump.solo else []:
        s.occupancy[spec.slot_index[block.space, block.slot]] = -2
    history = (dump.model_extra.get("round_tools") or {}).get("cards", {})
    reveals = dict(history.get(str(s.round), {}))
    for choices in history.values():
        for deck, key in choices.items():
            s.block_pile[spec.block_ids[deck, key]] = False
    if dump.solo:
        for key in dump.solo.cards or []:
            matches = [i for i, (_, card) in enumerate(spec.blocks) if card == key]
            if len(matches) == 1:
                s.block_pile[matches[0]] = False
                deck, card = spec.blocks[matches[0]]
                reveals[deck] = card
    for deck, card in reveals.items():
        s.log.append((0, f"revealed.{s.round}.{deck}", card))
        if not dump.solo or dump.solo.blocked is None:
            rules = game.rules.solo_decks[spec.index["solo_decks"][deck]]
            for block in next(c for c in rules.cards if c.id == card).blocks:
                s.occupancy[spec.slot_index[block.space, block.slot]] = -2
    if s.round > 1 and not history:
        game.assumptions.append(
            "이전 라운드 봉쇄 카드 미상 · 다음 공개는 남은 기회 풀 사용"
        )


def checkpoint(game, phase, passed, income_started):
    s = game.state
    if phase == "setup" and s.tokens[0] < 0:
        return
    s.stack.clear()
    if phase in {"setup", "start"} or (phase == "income" and not income_started):
        s.phase = phase
        game.schedule(
            Frame("SNAPSHOT", 0), stage("begin" if phase == "setup" else "income")
        )
    elif phase in {"endgame", "terminal"}:
        s.phase = "endgame"
        s.points[0, game.spec.index["score_kinds"][game.spec.settings.score]] = 0
        game.schedule(stage("finish"))
        game._pump()
    elif phase in {"pass", "cleanup"} or passed:
        s.passed[0] = True
        s.phase = phase if phase == "cleanup" else "pass"
        if phase != "cleanup":
            follow = (
                Frame("ABILITY", 0, (r,))
                for r in game.rules.passing
                if r.enabled
                and r.effect.op == "move_support"
                and r.effect.actor == "opponent"
            )
            game.schedule(decision("support"), *follow, stage("next"))
            game.assumptions.append("패스 확인 후 지원 이동 직전으로 결정 스택 복원")
        else:
            n = max(0, int(s.hand.sum()) - game.rules.rounds.cleanup_keep)
            if n:
                game.schedule(
                    Frame("DISCARD", 0, remaining=n, minimum=n), stage("reset")
                )
            else:
                game.schedule(Frame("SNAPSHOT", 0), stage("reset"))
    else:
        s.phase = "action"
        game.schedule(Frame("TURN", 0))
        if phase != "action":
            game.assumptions.append(
                "단계 경계 추정 · 관측 카운터를 유지한 플레이어 행동 차례"
            )


def from_tts_dump(dump, ruleset, geometry=None, *, color=None) -> SoloGame:
    dump = StateDump.model_validate(dump)
    color = choose_color(dump, color)
    player = dump.players[color]
    pos = (dump.position or {}).get(color, Position())
    char = pos.character_id or player.character_id
    game = RestoredGame(ruleset, 0, geometry=geometry, character=char)
    game.color, game.assumptions, game.bindings = (
        color,
        [],
        dump.bindings or DumpBindings(),
    )
    s, spec = game.state, game.spec
    if char is None:
        game.assumptions.append("캐릭터 미관측 · 첫 규칙 캐릭터로 결정화")
    if dump.round is None:
        game.assumptions.append("라운드 미관측 · 첫 라운드로 결정화")
    else:
        if not 1 <= dump.round <= game.rules.rounds.count:
            raise ValueError("라운드가 규칙 범위를 벗어났습니다")
        s.round = dump.round
    aliases = {v: k for k, v in game.bindings.points.items()}
    for field, vector, section in (
        ("res", s.resources, "resources"),
        ("income", s.income, "resources"),
        ("points", s.points, "score_kinds"),
    ):
        seen = set()
        for key, value in (getattr(player, field) or {}).items():
            key = aliases.get(key, key) if field == "points" else key
            if key not in spec.index[section]:
                game.assumptions.append(f"미대응 카운터 제외 · {field}.{key}")
                continue
            vector[0, spec.index[section][key]] = integral(value)
            seen.add(key)
        expected = (
            set(game.bindings.points)
            if field == "points" and game.bindings.points
            else set(spec.index[section])
        )
        if missing := sorted(expected - seen):
            game.assumptions.append(
                f"{field} 미관측 · 캐릭터 초기값 사용 ({', '.join(missing)})"
            )
    if player.diamonds is not None:
        s.diamonds[0] = integral(player.diamonds)
    else:
        game.assumptions.append("다이아 미관측 · 캐릭터 초기값 사용")
    game.dealt_round = (
        s.round if game.bindings.native_draw and player.hand is not None else None
    )
    restore_board(game, (dump.board or {}).get(color))
    restore_cards(
        game,
        player.hand,
        pos.tableau if pos.tableau is not None else player.tableau,
        pos.installed,
    )
    restore_support(game, dump.support)
    restore_slots(game, dump)
    for key, level in (pos.tracks or player.tracks or {}).items():
        i = spec.index["tracks"][key]
        if not isinstance(level, int) or not 0 <= level <= spec.track_limit[i]:
            raise ValueError(f"트랙 위치가 규칙 범위를 벗어났습니다 · {key}")
        s.tracks[0, i] = level
    if pos.industry is not None:
        i = spec.index["tracks"][spec.settings.industry]
        if len(pos.industry) != 2:
            raise ValueError("산업 마커 두 위치가 필요합니다")
        for marker, n in enumerate(pos.industry):
            if n is None:
                game.assumptions.append(f"산업 마커 {marker} 미관측 · 초기 위치 사용")
            elif not (-marker <= n <= spec.track_limit[i]):
                raise ValueError("산업 마커 위치가 규칙 범위를 벗어났습니다")
            else:
                (s.second if marker else s.tracks[0])[i] = n
    if not pos.tracks or pos.industry is None:
        game.assumptions.append("미관측 트랙·산업 마커는 초기 위치 사용")
    if pos.tech_tiles is None and dump.tech_tiles is None:
        game.assumptions.append("기술 타일 미관측 · 보유 없음으로 결정화")
    if (
        pos.passed is None
        and player.passed is None
        and dump.phase not in {"pass", "cleanup", "terminal"}
    ):
        game.assumptions.append("패스 여부 미관측 · 행동 가능으로 가정")
    for tech in pos.tech_tiles if pos.tech_tiles is not None else dump.tech_tiles or []:
        i = spec.index["tech_tiles"][tech.id]
        s.tech_tiles[0, i], s.flips_used[i] = 1, tech.flipped
    for kind, row in spec.rows[s.boards[0]].items():
        placed = int(np.count_nonzero(s.buildings[0] == spec.index["buildings"][kind]))
        slots = (pos.rows or {}).get(kind)
        if slots is None:
            slots = [slot.id for slot in row.slots[:placed]]
            if placed:
                game.assumptions.append(
                    f"{kind} 개인 보드 슬롯 · 배치 건물 수와 행 순서로 추정"
                )
        for key in slots:
            s.row_taken[spec.row_slots[kind, key]] = True
            slot = next(t for t in row.slots if t.id == key)
            for effect in slot.rewards:
                if effect.op == "modifier" and isinstance(effect.delta, int):
                    mods = s.modifiers[0]
                    mods[effect.target] = mods.get(effect.target, 0) + effect.delta
    s.passed[0] = pos.passed if pos.passed is not None else bool(player.passed)
    game.assumptions.append(
        "개인 디스크·이전 이벤트 횟수·진행 중 지불과 선택은 복원되지 않음"
    )
    income_history = (dump.model_extra.get("round_tools") or {}).get("income", {})
    income_started = str(s.round) in income_history.get(color, {})
    checkpoint(game, dump.phase, bool(s.passed[0]), income_started)
    return game
