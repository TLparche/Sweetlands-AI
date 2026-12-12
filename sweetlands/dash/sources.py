import json
from collections import defaultdict

import numpy as np

from .metrics import finite, validate_point


def read_json(path):
    with path.open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def read_metrics(path):
    points = {}
    skipped = 0
    with path.open("rb") as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                point = json.loads(line)
                validate_point(point)
                json.dumps(point, allow_nan=False)
            except (KeyError, TypeError, UnicodeError, ValueError, OverflowError):
                skipped += 1
                continue
            points[point["step"]] = point
    return [points[step] for step in sorted(points)], skipped


def statistics(scores, reported):
    result = {}
    quantiles = reported.get("quantiles") or {}
    rates = reported.get("exceedance") or {}
    if scores:
        values = np.asarray(scores, dtype=float)
        p10, p50, p90 = np.quantile(values, [0.1, 0.5, 0.9])
        result.update(
            games=len(scores),
            mean=float(values.mean()),
            std=float(values.std()),
            p10=float(p10),
            p50=float(p50),
            p90=float(p90),
        )
    else:
        result["games"] = reported.get("games", 0)
        for key in ("mean", "std"):
            result[key] = reported.get(key)
        for key, q in (("p10", "0.1"), ("p50", "0.5"), ("p90", "0.9")):
            result[key] = quantiles.get(q)
        if any(value is not None and not finite(value) for value in result.values()):
            raise ValueError("invalid score summary")
    for threshold in (250, 300):
        rate = next(
            (
                rates[k]
                for k in (str(threshold), f"{threshold}.0")
                if finite(rates.get(k))
            ),
            None,
        )
        if rate is None and scores:
            rate = sum(score > threshold for score in scores) / len(scores)
        result[f"gt{threshold}"] = rate
    return result


def read_result(path):
    doc = read_json(path)
    if "decisions_per_second" in doc:
        return "bench", {
            key: doc.get(key)
            for key in (
                "decisions_per_second",
                "games_per_second",
                "clone_microseconds",
                "scores",
            )
        }
    if "episodes" not in doc and "overall" not in doc:
        raise ValueError("unknown result format")
    scores = defaultdict(list)
    for row in doc.get("episodes", []):
        if not finite(row["score"]):
            raise ValueError("invalid score")
        scores[row.get("character")].append(row["score"])
    reports = {row["character"]: row for row in doc.get("by_character", [])}
    characters = [
        {"character": key, **statistics(scores.get(key, []), reports.get(key, {}))}
        for key in sorted(scores.keys() | reports.keys(), key=lambda key: key or "")
    ]
    overall = statistics(
        [n for group in scores.values() for n in group], doc.get("overall", {})
    )
    means = {
        stage: {key: stats["mean"] for key, stats in columns.items()}
        for stage, columns in doc.get("overall", {}).get("progress", {}).items()
    }
    if not means:
        breakdown = defaultdict(list)
        for row in doc.get("episodes", []):
            for key, value in row.get("breakdown", {}).items():
                breakdown[key].append(value)
        means["final"] = {
            key: float(np.mean(values)) for key, values in breakdown.items()
        }
    means.setdefault("final", {})["score"] = overall["mean"]
    return "evaluation", {
        **{
            key: doc.get(key)
            for key in (
                "agent",
                "ruleset_hash",
                "checkpoint",
                "factory",
                "games_per_second",
            )
        },
        "overall": overall,
        "progress": means,
        "by_character": characters,
    }
