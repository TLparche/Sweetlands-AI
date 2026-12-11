import hashlib
import json
import os
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile
from uuid import uuid4


class Conflict(ValueError):
    pass


def digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def checked(root, name):
    if not isinstance(name, str) or not name or PureWindowsPath(name).anchor:
        raise ValueError("상대 경로가 필요합니다")
    parts = name.replace("\\", "/").split("/")
    if any(part in ("", ".", "..") or ":" in part for part in parts):
        raise ValueError("허용되지 않은 경로입니다")
    target = (root / name).resolve()
    if not target.is_relative_to(root):
        raise ValueError("허용되지 않은 경로입니다")
    return target


def load(path, default=None):
    if not path.exists():
        return default
    with path.open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            file.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def encoded(value):
    return (
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
        + "\n"
    ).encode()


@contextmanager
def writer(root):
    path = checked(root, "review/writer.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as file:
        file.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX)
        yield


def log_records(path):
    if path.exists():
        with path.open(encoding="utf-8") as stream:
            yield from (json.loads(line) for line in stream if line.strip())


def recover(root):
    journal = checked(root, "review/transaction.json")
    record = load(journal)
    if record is None:
        return
    if record["target"]:
        target = checked(root, record["target"])
        current = digest(load(target))
        if current != digest(record["document"]):
            if current != record["previous"]:
                raise Conflict("저장 도중 파일이 외부에서 변경되었습니다")
            atomic(target, encoded(record["document"]))
    log = checked(root, "review/decisions.jsonl")
    line = (
        json.dumps(record["event"], ensure_ascii=False, sort_keys=True) + "\n"
    ).encode()
    with log.open("a+b") as stream:
        offset = record["offset"]
        if stream.tell() < offset:
            raise Conflict("검수 기록의 길이가 변경되었습니다")
        if offset:
            stream.seek(offset - 1)
            if stream.read(1) != b"\n":
                line = b"\n" + line
        stream.seek(offset)
        partial = stream.read(len(line) + 1)
        if not line.startswith(partial):
            raise Conflict("검수 기록의 마지막 행이 변경되었습니다")
        stream.write(line[len(partial) :])
        stream.flush()
        os.fsync(stream.fileno())
    journal.unlink()


def commit(
    root,
    item,
    action,
    before,
    after,
    note,
    *,
    target=None,
    document=None,
    previous=None,
    **extra,
):
    event = dict(
        ts=datetime.now(UTC).isoformat(),
        event_id=uuid4().hex,
        item=item,
        action=action,
        before_hash=digest(before),
        after_hash=digest(after),
        note=note,
        **extra,
    )
    log = checked(root, "review/decisions.jsonl")
    if log.exists() and not log.is_file():
        raise ValueError("검수 기록 파일을 열 수 없습니다")
    if target and digest(load(checked(root, target))) != previous:
        raise Conflict("파일이 변경되었습니다. 다시 열어 확인하세요")
    journal = checked(root, "review/transaction.json")
    atomic(
        journal,
        encoded(
            {
                "event": event,
                "target": target,
                "document": document,
                "previous": previous,
                "offset": log.stat().st_size if log.exists() else 0,
            }
        ),
    )
    recover(root)
