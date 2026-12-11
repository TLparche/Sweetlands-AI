from collections import Counter

import numpy as np

from sweetlands.engine.state import Frame
from sweetlands.ruleset import ruleset_hash
from sweetlands.tts.state_schema import StateDump

from .ledger import replay_ledger
from .view import engine_to_dump_view


def board_checks(game, board, add):
    s, spec = game.state, game.spec
    cells = set(np.flatnonzero(s.terrain[0] >= 0))
    disconnected = set()
    for group in game.components(cells | spec.capitals):
        if group.isdisjoint(spec.capitals):
            disconnected.update(group)
    road_set = set(np.flatnonzero(s.roads[0]))
    reached = set(spec.start_edges) & road_set
    queue = list(reached)
    while queue:
        more = (spec.edge_neighbors[queue.pop()] & road_set) - reached
        reached.update(more)
        queue.extend(more)
    for key in (r.id for r in board.roads):
        if spec.edges.get(key) not in reached:
            add(
                "board.road." + key,
                "배치",
                "연결 경로 없음",
                "도로 끝점·수도 연결 또는 변 판독 확인",
                "배치",
            )
    counts = Counter(h.id for h in board.hexes)
    sites = set()
    for cell in board.hexes:
        key = game.bindings.capitals.get(cell.id, cell.id)
        h = spec.hexes.get(key)
        name = "board." + cell.id
        if h is None or counts[cell.id] != 1:
            add(name, cell.id, "유일한 지도 칸 필요", "지도·면·스냅 확인", "배치")
            continue
        sites.add(h)
        add(
            name + ".capital",
            cell.capital,
            h in spec.capitals,
            "수도 좌표 대응 확인",
            "배치",
        )
        if cell.terrain:
            expected = spec.ground[h]
            expected = game.rules.terrain_types[expected].id if expected >= 0 else None
            add(
                name + ".terrain",
                cell.terrain,
                expected,
                "인쇄 지형 종류와 배치 비교",
                "배치",
            )
            if h in disconnected:
                add(
                    name,
                    "지형",
                    "수도 연결 없음",
                    "인접 지형의 누락 또는 불법 배치",
                    "배치",
                )
            add(
                name + ".flipped",
                bool(s.flipped[h]),
                bool(road_set & spec.incident[h]),
                "인접 도로에 따른 뒤집힘 확인",
                "배치",
            )
        if (
            cell.building
            and h not in spec.capitals
            and not (cell.terrain and s.flipped[h])
        ):
            add(
                name + ".building",
                cell.building,
                "수도 또는 뒤집힌 타일 필요",
                "건물 위치·타일 상태 확인",
                "배치",
            )
        if cell.rabbit and not cell.building:
            add(
                name + ".rabbit",
                True,
                "건물 필요",
                "토큰 위치 또는 건물 판독 확인",
                "배치",
            )
    if len(sites) != len(spec.hexes):
        add("board.hexes", len(sites), len(spec.hexes), "지도 칸 누락", "배치")


def pass_checks(game, record, add, unavailable):
    if not record:
        return
    if record.round != game.state.round:
        unavailable.append("패스 내역과 엔진 라운드가 다름")
        return
    rules = {
        r.id: r
        for r in (*game.rules.passing, *game.rules.scoring)
        if r.enabled and r.trigger == "pass"
    }
    for row in record.rows:
        name = "pass." + row.id
        if row.manual or row.id not in rules:
            unavailable.append(name + " · 수동 항목 또는 미대응 규칙")
            continue
        probe = game.clone()
        probe.state.stack.clear()
        before = probe.state.points[0].copy()
        probe.schedule(Frame("ABILITY", 0, (rules[row.id],)))
        try:
            probe._pump()
        except (ValueError, NotImplementedError) as exc:
            unavailable.append(f"{name} · {exc}")
            continue
        if probe.state.stack:
            unavailable.append(name + " · 추가 결정 필요")
            continue
        delta = probe.state.points[0] - before
        engine = {
            "points." + game.bindings.points.get(k, k): int(delta[i])
            for k, i in game.spec.index["score_kinds"].items()
            if delta[i]
        }
        for key in sorted(row.deltas.keys() | engine.keys()):
            add(
                name + "." + key,
                row.deltas.get(key, 0),
                engine.get(key, 0),
                "패스 규칙·카드 능력 정책·소유 판독 확인",
                "패스",
            )
        if not (row.deltas or engine):
            add(name, 0, 0, "패스 점수 변화 없음", "패스")


def compare(dump, game):
    dump = StateDump.model_validate(dump)
    view = engine_to_dump_view(game)
    rows, unavailable = [], []
    color = game.color

    def add(item, tts, engine, reason, group):
        rows.append(
            {
                "group": group,
                "item": item,
                "tts": tts,
                "engine": engine,
                "status": "일치" if tts == engine else "불일치",
                "cause": "" if tts == engine else reason,
            }
        )

    if dump.ruleset_hash:
        add(
            "ruleset_hash",
            dump.ruleset_hash,
            ruleset_hash(game.rules),
            "빌드와 현재 규칙 버전 확인",
            "규칙",
        )
    player, actual = dump.players[color], view["players"][color]
    for group in ("res", "income", "points"):
        for key, v in (getattr(player, group) or {}).items():
            add(
                group + "." + key,
                v,
                actual[group].get(key),
                "카운터 ID·복원값 확인",
                "복원",
            )
    if player.diamonds is not None:
        add(
            "diamonds",
            player.diamonds,
            actual["diamonds"],
            "다이아 판독·복원값 확인",
            "복원",
        )
    if dump.phase == "setup":
        char = game.rules.characters[game.state.characters[0]]
        for key, value in (player.res or {}).items():
            add(
                "setup.res." + key,
                value,
                char.starting_resources.get(key, 0),
                "캐릭터별 준비 자원 확인",
                "초기",
            )
        for key, value in (player.income or {}).items():
            add(
                "setup.income." + key,
                value,
                char.starting_income.get(key, 0),
                "캐릭터별 초기 수입 확인",
                "초기",
            )
        if player.diamonds is not None:
            add(
                "setup.diamonds",
                player.diamonds,
                char.starting_diamonds,
                "캐릭터별 초기 다이아 확인",
                "초기",
            )
    board = (dump.board or {}).get(color)
    if board:
        board_checks(game, board, add)
        for warning in board.warnings:
            add("board.warning", warning, None, "겹친 말 또는 스냅 판독 확인", "배치")
    else:
        unavailable.append("영지 보드 미관측")
    pos = (dump.position or {}).get(color)
    if game.procedure.card_effects == "skip" and game.state.tableau.any():
        unavailable.append("사용 카드 능력 · 현재 엔진의 생략 정책 적용")
    if pos and board:
        counts = Counter(h.building for h in board.hexes if h.building)
        for key, slots in (pos.rows or {}).items():
            add(
                "rows." + key,
                len(slots),
                counts[key],
                "개인 보드에서 비운 칸과 영지 건물 수 비교",
                "배치",
            )
        if pos.unlocks is not None:
            add(
                "unlocks",
                pos.unlocks,
                view["position"][color]["unlocks"],
                "개인 보드 행 해금 확인",
                "배치",
            )
    if dump.solo and dump.solo.cards and dump.solo.blocked is not None:
        cards = {card.id: card for deck in game.rules.solo_decks for card in deck.cards}
        if all(key in cards for key in dump.solo.cards):
            expected = sorted(
                {
                    (b.space, b.slot)
                    for key in dump.solo.cards
                    for b in cards[key].blocks
                }
            )
            observed = sorted({(b.space, b.slot) for b in dump.solo.blocked})
            add(
                "solo.blocked",
                observed,
                expected,
                "공개 카드와 봉쇄 슬롯 매핑 확인",
                "봉쇄",
            )
    breakdown = game.score_breakdown()
    calc = (dump.tts_score or {}).get(color, {})
    if not calc:
        unavailable.append("원본 계산기 숫자 없음")
    for key, v in calc.items():
        if key == "total":
            score = int(game.scores()[0])
        else:
            matched = game.bindings.calculator.get(key, [key])
            if not matched or any(k not in breakdown for k in matched):
                unavailable.append("계산기 항목 미대응 · " + key)
                continue
            score = sum(breakdown[k] for k in matched)
        add(
            "calculator." + key,
            v,
            score,
            "계산기 마지막 갱신 시점·환산 규칙 확인",
            "종료 점수",
        )
    record = (dump.pass_score or {}).get(color)
    if record:
        pass_checks(game, record, add, unavailable)
    else:
        unavailable.append("패스 내역 미관측")
    ledger = replay_ledger(dump, game, add)
    if not ledger:
        unavailable.append("원장 행 없음")
    return {
        "color": color,
        "seq": dump.seq,
        "round": dump.round,
        "phase": dump.phase,
        "score_breakdown": breakdown,
        "total": int(game.scores()[0]),
        "checks": rows,
        "mismatches": [r for r in rows if r["status"] == "불일치"],
        "ledger": ledger,
        "assumptions": game.assumptions
        + (
            [
                "원장 행의 시작 잔액은 현재 카운터에서 역산 · 각 행동을 해당 행 직전 잔액에서 독립 재생"
            ]
            if ledger
            else []
        ),
        "unavailable": unavailable,
        "warnings": dump.warnings,
    }
