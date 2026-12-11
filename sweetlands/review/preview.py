import json


def quantity(value):
    if not isinstance(value, dict):
        return str(value)
    key, arg = next(iter(value.items()))
    if key in ("count", "level"):
        return f"{arg} " + ("개수" if key == "count" else "단계")
    parts = [quantity(v) for v in arg]
    if key == "mul":
        return "(" + " × ".join(parts) + ")"
    if key == "floor_div":
        return f"({parts[0]} ÷ {parts[1]} 내림)"
    return ("최솟값" if key == "min" else "최댓값") + "(" + ", ".join(parts) + ")"


def condition(node):
    match node["test"]:
        case "compare":
            symbol = {"eq": "=", "ne": "≠", "lt": "<", "le": "≤", "gt": ">", "ge": "≥"}
            return f"{quantity(node['left'])} {symbol[node['cmp']]} {quantity(node['right'])}"
        case "holding":
            return f"{node['resource']} 보유량 {node['at_least']} 이상"
        case "level":
            return f"{node['track']} 단계 {node['at_least']} 이상"
        case "round":
            return f"{node['number']}번째 라운드"
        case _:
            return f"참가자 {node['number']}명"


def effect(node):
    op = node["op"]
    limit = "최대 " if node.get("up_to") else ""
    match op:
        case "gain" | "pay" | "gain_income":
            values = ", ".join(f"{k} {quantity(v)}" for k, v in node["res"].items())
            return (
                values
                + " "
                + {"gain": "획득", "pay": "지불", "gain_income": "수입 증가"}[op]
            )
        case "points" | "diamond":
            return f"{node.get('kind', '다이아')} {quantity(node['q'])} 증감"
        case "draw" | "discard" | "rabbit":
            return (
                limit
                + quantity(node["n"])
                + {"draw": "장 뽑기", "discard": "장 버리기", "rabbit": "개 배치"}[op]
            )
        case "place_terrain" | "place_road":
            label = ", ".join(node.get("types", [])) or "도로"
            return f"{label} {node['min']}~{node['max']}개 배치"
        case "build":
            return f"{', '.join(node['kinds'])} 최대 {node['max']}개 건설"
        case "track":
            return f"{node['track']} {limit}{quantity(node['steps'])}단계 이동"
        case "take_disc" | "return_disc":
            return "디스크 가져오기" if op == "take_disc" else "디스크 반납"
        case "collect":
            return f"{node['section']}의 {node['trigger']} 효과 적용"
        case "reveal_blocks":
            return f"{', '.join(node['decks'])} 차단 공개"
        case "move_support":
            actor = "본인" if node["actor"] == "player" else "상대"
            to = "다른 빈 칸" if node["destination"] == "other_open" else "방금 비운 칸"
            return f"{actor} 지원물을 {to}으로 이동"
        case "convert":
            a, b = node["rate"]
            return f"{node['from']} {a}개를 {node['to']} {b}개로 교환"
        case "seq":
            return " → ".join(effect(v) for v in node["effects"])
        case "choice":
            return (
                f"{node['pick']}개 선택 ("
                + " / ".join(map(effect, node["options"]))
                + ")"
            )
        case "repeat":
            count = (
                quantity(node["times"]) + "회"
                if "times" in node
                else node["per"] + "마다"
            )
            return f"{count} 반복 ({effect(node['effect'])})"
        case "if":
            result = f"{condition(node['cond'])}이면 {effect(node['then'])}"
            return result + (
                f", 그 외에는 {effect(node['else'])}" if "else" in node else ""
            )
        case "modifier":
            return f"{node['target']}에 {quantity(node['delta'])} 가산"
        case "allocate_steps":
            group = (
                node["group"]
                if isinstance(node["group"], str)
                else "합계가 가장 낮은 그룹"
            )
            return f"{group}에 {node['steps']}단계 배분 ({', '.join(node['tracks'])}), 미결 시 {effect(node['unresolved'])}"
        case "manual":
            return "직접 확인 · " + node["note_ref"]
        case _:
            return json.dumps(node, ensure_ascii=False)


def preview(node, path=""):
    lines = []
    if isinstance(node, list):
        for i, value in enumerate(node, 1):
            lines.extend(preview(value, f"{path} {i}"))
    elif isinstance(node, dict):
        if "op" in node:
            return [f"{path} · {effect(node)}".strip()]
        if "trigger" in node:
            triggers = {
                "immediate": "즉시",
                "income": "수입 시",
                "pass": "패스 시",
                "endgame": "종료 시",
                "ongoing": "상시",
            }
            path = (path + " " + triggers.get(node["trigger"], node["trigger"])).strip()
            if node.get("cond"):
                path += f" ({condition(node['cond'])})"
        labels = {
            "cost": "비용",
            "rewards": "보상",
            "effect": "효과",
            "abilities": "능력",
        }
        for k, value in node.items():
            if k not in ("review", "cond"):
                lines.extend(preview(value, (path + " " + labels.get(k, k)).strip()))
    return lines
