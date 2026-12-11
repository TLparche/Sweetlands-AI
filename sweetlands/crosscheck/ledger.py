from sweetlands.engine.interpreter import Unavailable
from sweetlands.engine.state import Frame


def counter_values(game):
    s, spec, bindings = game.state, game.spec, game.bindings
    result = {}
    for key, i in spec.index["resources"].items():
        result[key] = int(s.resources[0, i])
        result["income." + key] = int(s.income[0, i])
    for key, i in spec.index["score_kinds"].items():
        result["points." + bindings.points.get(key, key)] = int(s.points[0, i])
    result[bindings.diamond or "diamonds"] = int(s.diamonds[0])
    return result


def _apply_delta(game, deltas):
    s, aliases = game.state, {v: k for k, v in game.bindings.points.items()}
    for key, n in deltas.items():
        if n != int(n):
            raise ValueError("정수 원장 변화량이 필요합니다")
        if key == (game.bindings.diamond or "diamonds"):
            s.diamonds[0] += int(n)
        elif key.startswith("points."):
            name = key.removeprefix("points.")
            s.points[0, game.spec.index["score_kinds"][aliases.get(name, name)]] += int(
                n
            )
        else:
            name = key.removeprefix("income.")
            vector = s.income if name != key else s.resources
            vector[0, game.spec.index["resources"][name]] += int(n)


def _counter_program(effects):
    result = []
    for e in effects:
        if e.op == "seq":
            result.extend(_counter_program(e.effects))
        elif (
            e.op in {"pay", "gain", "gain_income"}
            and all(type(n) is int for n in e.res.values())
            or e.op in {"diamond", "points"}
            and type(e.q) is int
        ):
            result.append(e)
        elif e.op not in {
            "discard",
            "draw",
            "place_road",
            "place_terrain",
            "build",
            "mixed_placement",
            "track",
        }:
            raise ValueError("분기·수동 효과·과거 조건을 확정할 수 없음")
    return result


def replay_ledger(dump, game, add):
    entries = [e for e in dump.ledger_tail or [] if e.color == game.color]
    replay = game.clone()
    replay.state.stack.clear()
    result = []
    if not entries:
        return result
    totals = counter_values(game)
    if any(k not in totals for e in entries for k in e.deltas):
        return [{"status": "미검증", "reason": "원장에 대응하지 않는 카운터 포함"}]
    for e in reversed(entries):
        _apply_delta(replay, {k: -n for k, n in e.deltas.items()})
    for e in entries:
        before = counter_values(replay)
        row = {"seq": e.seq, "round": e.round, "kind": e.kind, "tts_delta": e.deltas}
        observed = {k: v + e.deltas.get(k, 0) for k, v in before.items()}
        pair = tuple(e.note.rsplit(".", 1))
        if e.kind == "action" and pair in replay.spec.slot_index:
            space, slot = replay.spec.slots[replay.spec.slot_index[pair]]
            probe = replay.clone()
            try:
                effects = (*space.cost, *slot.cost, *space.rewards, *slot.rewards)
                program = _counter_program(effects)
                mode = "카운터 재생"
                if (
                    tuple(program) == effects
                    and 1 <= e.round <= game.rules.rounds.count
                ):
                    probe.state.round = e.round
                    probe.state.phase = "action"
                    probe.state.passed[0] = False
                    for other in space.slots:
                        target = probe.spec.slot_index[space.id, other.id]
                        probe.state.occupancy[target] = -1 if other.id == slot.id else 0
                    probe.schedule(Frame("TURN", 0))
                    probe.apply(probe.layout.encode("space", *pair))
                    mode = "행동 재생"
                else:
                    for effect in program:
                        probe.execute(0, effect)
                after = counter_values(probe)
                keys = sorted(
                    set(e.deltas) | {k for k in after if after[k] != before[k]}
                )
                row.update(
                    status=mode,
                    action=list(pair),
                    tts={k: observed[k] for k in keys},
                    engine={k: after[k] for k in keys},
                )
                for k in keys:
                    add(
                        f"ledger.{e.seq}.{k}",
                        observed[k],
                        after[k],
                        "고정 비용·보상 차이 또는 원장 밖 수동 조정",
                        "원장",
                    )
            except (Unavailable, ValueError) as exc:
                row.update(status="미검증", reason=str(exc))
        else:
            row.update(
                status="미검증", reason="행동칸·슬롯 또는 과거 선택을 확인할 수 없음"
            )
        result.append(row)
        _apply_delta(replay, e.deltas)
    return result
