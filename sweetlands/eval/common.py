import json
import multiprocessing
import os
from contextlib import contextmanager
from functools import partial
from importlib import import_module
from pathlib import Path
from tempfile import NamedTemporaryFile

from sweetlands.engine import Game, GameSpec
from sweetlands.paths import PrivateDataMissing, private_dir
from sweetlands.ruleset import load_ruleset, ruleset_hash

TOY = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "ruleset_toy"


def character_factories(directory, builder=None):
    rules = load_ruleset(directory)
    if isinstance(builder, str):
        module, separator, name = builder.partition(":")
        if not separator or not module or not name:
            raise ValueError("factory builder must be module:callable")
        builder = getattr(import_module(module), name)
    factories = {}
    for character in sorted(rules.characters, key=lambda item: item.id) or [None]:
        key = character.id if character is not None else None
        if builder is None:
            selected = (
                rules.model_copy(update={"characters": [character]})
                if character
                else rules
            )
            factories[key] = partial(Game, GameSpec(selected))
        else:
            factories[key] = builder(rules, key)
    return ruleset_hash(rules), factories


def engine_config(game):
    cls = type(game.procedure)
    return {
        "spec_signature": game.spec.signature,
        "procedure": f"{cls.__module__}.{cls.__qualname__}",
        "procedure_config": json.loads(json.dumps(game.procedure.configuration())),
        "players": game.players,
        "policy": game.policy,
    }


def check_output(ruleset, output):
    try:
        private = private_dir().resolve()
    except PrivateDataMissing:
        private = None
    source = Path(ruleset).resolve()
    override = os.environ.get("SWEETLANDS_RULESET")
    is_private = (private and source.is_relative_to(private)) or (
        override and source == Path(override).resolve()
    )
    if is_private and Path(output).resolve().is_relative_to(
        Path(__file__).resolve().parents[2]
    ):
        raise ValueError("choose an output outside the repository for private data")


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def save_episodes(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        with temp.open("w", encoding="utf-8") as stream:
            for row in rows:
                stream.write(
                    json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n"
                )
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def map_games(function, jobs, procs):
    if procs < 1:
        raise ValueError("process count must be positive")
    if procs == 1:
        yield map(function, jobs)
    else:
        count = min(procs, len(jobs))
        with multiprocessing.get_context("spawn").Pool(count) as pool:
            yield pool.imap(function, jobs, chunksize=max(1, len(jobs) // (4 * count)))
