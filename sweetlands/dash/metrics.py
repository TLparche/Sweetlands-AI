import json
import math
from datetime import UTC, datetime
from pathlib import Path


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate_point(point):
    for key in ("step", "games"):
        if type(point[key]) is not int or point[key] < 0:
            raise ValueError(f"{key} must be a nonnegative integer")
    for key in ("mean", "p10", "p50", "p90", "gt250", "gt300"):
        if not finite(point[key]):
            raise ValueError(f"{key} must be finite")
    if not (0 <= point["gt300"] <= point["gt250"] <= 1):
        raise ValueError("expected exceedance fractions in descending order")
    if not (point["p10"] <= point["p50"] <= point["p90"]):
        raise ValueError("expected percentiles in ascending order")
    if not isinstance(point["by_character"], dict):
        raise TypeError("expected by_character to be an object")


class MetricsWriter:
    def __init__(self, run_dir):
        self.path = Path(run_dir) / "metrics.jsonl"

    def write(
        self,
        *,
        step,
        games,
        mean,
        p10,
        p50,
        p90,
        gt250,
        gt300,
        by_character=None,
        time=None,
        **extra,
    ):
        point = dict(
            step=step,
            time=datetime.now(UTC).isoformat() if time is None else time,
            games=games,
            mean=mean,
            p10=p10,
            p50=p50,
            p90=p90,
            gt250=gt250,
            gt300=gt300,
            by_character={} if by_character is None else by_character,
            **extra,
        )
        validate_point(point)
        line = json.dumps(point, ensure_ascii=False, allow_nan=False) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab") as stream:
            stream.write(line.encode("utf-8"))
