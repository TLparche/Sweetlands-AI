import hashlib
import json
import os
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory


def panels(directory, characters):
    directory.mkdir(parents=True, exist_ok=True)
    sealed = directory / "seeds.json"
    public = directory / "seeds-open.json"
    published = directory / ".seed-panels"
    if not sealed.exists() and not published.exists():
        random = secrets.SystemRandom()
        doc = {k: {} for k in ("train", "dev", "calibration", "blind")}
        for number, ch in enumerate(sorted(characters)):
            for part, (name, count) in enumerate(
                (("train", 65536), ("dev", 100), ("calibration", 1000), ("blind", 1000))
            ):
                base = ((number + 1) * 4 + part) << 40
                doc[name][ch] = [base + n for n in random.sample(range(1 << 40), count)]
        data = json.dumps(doc, separators=(",", ":")).encode()
        view = {k: v for k, v in doc.items() if k != "blind"}
        view["sealed_sha256"] = hashlib.sha256(data).hexdigest()
        with TemporaryDirectory(dir=directory) as work:
            prepared = Path(work) / "prepared"
            prepared.mkdir()
            (prepared / sealed.name).write_bytes(data)
            (prepared / public.name).write_text(
                json.dumps(view, separators=(",", ":")), encoding="utf-8"
            )
            try:
                prepared.rename(published)
            except OSError:
                if not published.is_dir():
                    raise
    if published.is_dir():
        for path in (public, sealed):
            if not path.exists():
                try:
                    os.link(published / path.name, path)
                except FileExistsError:
                    pass
    with public.open(encoding="utf-8") as stream:
        view = json.load(stream)
    if set(view["train"]) != set(characters):
        raise ValueError("seed panel characters differ")
    return view
