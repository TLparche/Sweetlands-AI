import json
import re


def scalar(text):
    if text.startswith('"'):
        value = json.loads(text)
        if isinstance(value, str):
            return value
    elif text.startswith("'") and text.endswith("'"):
        return text[1:-1].replace("''", "'")
    elif text and text[0] not in "!&*|>{[\u0060%@":
        return text
    raise ValueError("지원하지 않는 판정 값입니다")


def read_rulings(path):
    if not path.exists():
        return []
    records = []
    field = None
    for i, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith("- id: "):
            records.append({"id": scalar(line[6:])})
            field = None
        elif records and (
            match := re.fullmatch(
                r"  (question|candidates|pages|provisional): *(.*)", line
            )
        ):
            field, value = match.groups()
            if field in records[-1]:
                raise ValueError(f"판정 파일 {i}행에 중복 필드가 있습니다")
            records[-1][field] = (
                [] if field == "candidates" and not value else scalar(value)
            )
        elif records and field == "candidates" and line.startswith("    - "):
            records[-1][field].append(scalar(line[6:]))
        else:
            raise ValueError(f"판정 파일 {i}행의 형식을 확인하세요")
    if any(
        not isinstance(r.get("candidates"), list) or not r["candidates"]
        for r in records
    ):
        raise ValueError("판정 후보 목록을 확인하세요")
    if len({r["id"] for r in records}) != len(records):
        raise ValueError("판정 ID가 겹칩니다")
    return records
