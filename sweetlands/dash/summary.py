import json
import tomllib
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

from .sources import read_json, read_metrics, read_result

DEFAULT_SOURCES = (
    "work/t13/eval/*.json",
    "work/t18/eval/*.json",
    "runs/*/metrics.jsonl",
    "runs/*/eval/*.json",
)


def stamp(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_size


def run_name(path):
    parts = path.parts
    if len(parts) >= 3 and parts[0] == "runs":
        return parts[1]
    return path.parent.as_posix() if path.suffix == ".jsonl" else None


def group_runs(metrics, evaluations):
    runs = defaultdict(lambda: {"points": [], "evaluations": []})
    for row in metrics:
        runs[row["run"]]["points"].extend(row["points"])
    for row in evaluations:
        if row["run"] is not None:
            runs[row["run"]]["evaluations"].append(row["label"])
    for group in runs.values():
        group["points"].sort(key=lambda point: point["step"])
    return [{"name": name, **runs[name]} for name in sorted(runs)]


class SummaryStore:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self._cache = {}
        self._lock = Lock()
        self._signature = None
        self._result = None

    def read(self):
        with self._lock:
            return self._summary()

    def _load(self, path, version, reader):
        key = path, reader
        cached = self._cache.get(key)
        if cached is None or cached[0] != version:
            cached = (version, reader(path))
            self._cache[key] = cached
        return cached[1]

    def _sources(self, patterns):
        if not isinstance(patterns, (list, tuple)) or not all(
            isinstance(p, str) for p in patterns
        ):
            raise ValueError("dash.sources must be a list of globs")
        found = set()
        for pattern in patterns:
            rule = Path(pattern)
            if rule.is_absolute():
                rule = rule.relative_to(self.root)
            if not rule.parts or ".." in rule.parts:
                raise ValueError("expected a private data glob")
            for path in self.root.glob(rule.as_posix()):
                if (
                    path.suffix in {".json", ".jsonl"}
                    and path.is_file()
                    and path.resolve().is_relative_to(self.root)
                ):
                    found.add(path)
        return found

    def _summary(self):
        config = self.root / "config.toml"
        config_version = stamp(config)
        settings = (
            self._load(config, config_version, _settings) if config_version else {}
        )
        labels = self.root / "ruleset" / "characters.json"
        label_version = stamp(labels)
        paths = self._sources(settings.get("sources", DEFAULT_SOURCES))
        versions = {path: stamp(path) for path in sorted(paths)}
        reference = self.root / "work/r2m/benchmarks.json"
        reference_version = (
            stamp(reference) if reference.resolve().is_relative_to(self.root) else None
        )
        signature = config_version, label_version, reference_version, versions
        if signature == self._signature:
            return self._result
        names = self._load(labels, label_version, _labels) if label_version else {}
        names = names | settings.get("character_names", {})
        live = paths | {config, labels, reference}
        self._cache = {
            key: value for key, value in self._cache.items() if key[0] in live
        }
        records = defaultdict(list)
        warnings = []
        comparison = None
        if reference_version:
            try:
                comparison = self._load(reference, reference_version, _reference)
            except (OSError, AttributeError, KeyError, TypeError, ValueError):
                warnings.append("기준 비교 파일 형식을 확인하세요")
        for path, version in versions.items():
            if version is None:
                continue
            relative = path.relative_to(self.root)
            label = relative.as_posix()
            try:
                if path.suffix == ".jsonl":
                    points, skipped = self._load(path, version, read_metrics)
                    if skipped:
                        warnings.append(f"{label} · 읽을 수 없는 기록 {skipped}줄")
                    kind, data = "metrics", {"points": points}
                else:
                    kind, data = self._load(path, version, _checked_result)
            except (
                OSError,
                AttributeError,
                TypeError,
                ValueError,
                KeyError,
                OverflowError,
            ):
                warnings.append(f"{label} · 파일 형식을 확인하세요")
                continue
            records[kind].append(
                {
                    "label": label,
                    "run": run_name(relative),
                    "mtime_ns": version[0],
                    **data,
                }
            )
        for rows in records.values():
            rows.sort(key=lambda row: (-row["mtime_ns"], row["label"]))
        latest = max(
            (rows[0]["mtime_ns"] for rows in records.values() if rows), default=None
        )
        metrics, evaluations = records["metrics"], records["evaluation"]
        self._result = {
            "updated_at": datetime.fromtimestamp(latest / 1e9, UTC).isoformat()
            if latest is not None
            else None,
            "best": best_score(metrics, evaluations),
            "evaluations": evaluations,
            "benchmarks": records["bench"],
            "comparison": comparison,
            "character_names": names,
            "runs": group_runs(metrics, evaluations),
            "warnings": warnings,
        }
        self._signature = signature
        return self._result


def best_score(metrics, evaluations):
    candidates = [(row, row["overall"]) for row in evaluations]
    candidates.extend((row, row["points"][-1]) for row in metrics if row["points"])
    ranked = [(row, stats) for row, stats in candidates if stats["mean"] is not None]
    if not ranked:
        return None
    source, stats = max(ranked, key=lambda pair: (pair[1]["mean"], pair[0]["mtime_ns"]))
    return {
        "label": source["label"],
        **{key: stats[key] for key in ("mean", "gt250", "gt300")},
    }


def _settings(path):
    with path.open("rb") as stream:
        return tomllib.load(stream).get("dash", {})


def _labels(path):
    return {row["id"]: row["label"] for row in read_json(path) if row.get("label")}


def _checked_result(path):
    kind, data = read_result(path)
    json.dumps(data, allow_nan=False)
    return kind, data


def _reference(path):
    doc = read_json(path)
    if not isinstance(doc["metrics"], dict) or not isinstance(doc["games"], list):
        raise TypeError("invalid reference")
    for row in doc["games"]:
        if not isinstance(row["label"], str) or not isinstance(row["final"], dict):
            raise TypeError("invalid reference game")
        if not isinstance(row.get("estimated", []), list):
            raise TypeError("invalid estimates")
    if not isinstance(doc.get("round_metrics", {}), dict) or not isinstance(
        doc.get("sums", {}), dict
    ):
        raise TypeError("invalid reference metrics")
    if any(not isinstance(keys, list) for keys in doc.get("sums", {}).values()):
        raise TypeError("invalid reference totals")
    json.dumps(doc, allow_nan=False)
    return doc
