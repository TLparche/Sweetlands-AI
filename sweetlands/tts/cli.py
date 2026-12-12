import argparse
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from sweetlands import paths
from sweetlands.ruleset.stage import StaleStage

from .build import HELLO, build
from .bundle import build_bundle
from .hud_assets import bind_hud
from .save import dump_save, iter_objects, load_save, script_sha256, sha256
from .sldata import build_sldata, generate_hooks, hook_specs, hud_xml
from .sldata_board import generate_board_map
from .sldata_round import check_income_hooks, generate_track_map

SAVE = "SL-Auto.json"
MANIFEST = "build-manifest.json"
THUMBNAIL = "SL-Auto.png"


def input_locations(args, out):
    locations = {}
    if args.hello:
        locations["mode"] = "hello"
    for key in ("bundle", "xml", "hooks", "hud"):
        value = getattr(args, key)
        if value is not None:
            path = value.resolve()
            try:
                locations[key] = os.path.relpath(path, out)
            except ValueError:
                locations[key] = str(path)
    if args.name != "SL-Auto":
        locations["name"] = args.name
    if args.discard_face is not None:
        locations["discard_face"] = args.discard_face
    return locations


def read_inputs(out, locations, source=None):
    if not isinstance(locations, dict) or not locations.keys() <= {
        "bundle",
        "xml",
        "hooks",
        "hud",
        "discard_face",
        "name",
        "mode",
    }:
        raise ValueError("invalid build input locations")
    if any(not isinstance(item, str) for item in locations.values()):
        raise ValueError("invalid build input value")
    if locations.get("mode") not in {None, "hello"}:
        raise ValueError("invalid build mode")
    files = {
        key: out / value
        for key, value in locations.items()
        if key not in {"name", "mode", "discard_face"}
    }
    if "hooks" not in files:
        default = paths.private_dir() / "tts" / "hooks.json"
        if default.is_file():
            files["hooks"] = default
    tool = {}
    data = None
    hello = locations.get("mode") == "hello"
    if not hello and ("bundle" not in files or "xml" not in files):
        data = build_sldata(paths.private_dir())
    hooks = json.loads(files["hooks"].read_bytes()) if "hooks" in files else []
    assets = []
    if data is not None and "hud" not in files:
        folder = files["hooks"].parent if "hooks" in files else paths.private_dir() / "tts"
        default = folder / "hud.json"
        if default.is_file():
            files["hud"] = default
    if "hud" in files:
        if data is None:
            raise ValueError("HUD profile requires built-in automation or XML")
        profile = json.loads(files["hud"].read_bytes())
        if source is None:
            source = paths.private_path("source_save").read_bytes()
        assets = bind_hud(profile, load_save(source), data, hooks)
    face = locations.get("discard_face", "up")
    if face not in {"down", "up", "keep"}:
        raise ValueError("invalid discard face")
    if data is not None:
        data["discard_face"] = face
    if "bundle" in files:
        bundle = files["bundle"].read_bytes().decode("utf-8")
    elif hello:
        bundle = HELLO
        tool["builtin_hello"] = True
    else:
        bundle = build_bundle(
            data, {"build_id": "@BUILD_ID@", "ruleset_hash": data["ruleset_hash"]}
        )
        tool["builtin_automation"] = True
    if tool.get("builtin_automation") and "hooks" in locations:
        check_income_hooks(data, hooks)
    if tool.get("builtin_automation") and "hooks" not in locations:
        expected = hook_specs(paths.private_dir(), data)
        if "hooks" in files and hooks != expected:
            raise ValueError(
                "default hook bindings are stale; run sl-tts hooks generate"
            )
        hooks = expected
    xml = None
    if "xml" in files:
        xml = files["xml"].read_bytes().decode("utf-8")
    elif data is not None:
        xml = hud_xml(data)
    inputs = {
        "expected_sha256": paths.private_config()["paths"]["source_save_sha256"],
        "global_appendix": bundle,
        "xml_appendix": xml,
        "hooks": hooks,
        "save_name": locations.get("name", "SL-Auto"),
        "build_info": tool,
        "ui_assets": assets,
    }
    return inputs, files.values()


@contextmanager
def publish_lock(out):
    if os.name == "nt":
        flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_TEMPORARY
        fd = os.open(out / ".sl-tts.lock", flags)
    else:
        import fcntl

        fd = os.open(out, os.O_RDONLY)
    try:
        if os.name != "nt":
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def publish(out, artifacts):
    out.mkdir(parents=True, exist_ok=True)
    with (
        publish_lock(out),
        tempfile.TemporaryDirectory(dir=out, prefix=".sl-tts-") as folder,
    ):
        pending = Path(folder)
        existing = set()
        for name, content in artifacts.items():
            (pending / name).write_bytes(content)
            target = out / name
            if target.exists():
                (pending / (name + ".bak")).write_bytes(target.read_bytes())
                existing.add(name)
        replaced = []
        try:
            for name in artifacts:
                (pending / name).replace(out / name)
                replaced.append(name)
        except OSError:
            for name in reversed(replaced):
                if name in existing:
                    (pending / (name + ".bak")).replace(out / name)
                else:
                    (out / name).unlink()
            raise


def run(args):
    source_file = paths.private_path("source_save")
    source = source_file.read_bytes()
    if args.command == "board-map":
        if sha256(source) != paths.private_config()["paths"]["source_save_sha256"]:
            raise ValueError("source SHA-256 mismatch")
        root = paths.private_dir()
        mapping = generate_board_map(root, load_save(source))
        publish(root / "tts", {"board-map.json": dump_save(mapping)})
        return
    if args.command in {"hooks", "track-map"}:
        if sha256(source) != paths.private_config()["paths"]["source_save_sha256"]:
            raise ValueError("source SHA-256 mismatch")
        root = paths.private_dir()
        if args.command == "track-map":
            from sweetlands.ruleset import load_ruleset
            from sweetlands.ruleset.stage import effective_dir

            mapping = generate_track_map(load_save(source), root, load_ruleset(effective_dir(root)))
            publish(root / "tts", {"track-map.json": dump_save(mapping)})
            print(f"track-map OK  markers={len(mapping['markers'])}")
            return
        hooks = generate_hooks(load_save(source), root, build_sldata(root))
        publish(args.out or root / "tts", {"hooks.json": dump_save(hooks)})
        print(
            f"hooks OK  objects={len(hooks)}  functions={sum(len(h['wrap']) for h in hooks)}"
        )
        return
    if args.command == "inspect":
        for path, obj in iter_objects(load_save(source)):
            guid = obj.get("GUID", "")
            script = obj.get("LuaScript", "")
            if (args.guid is not None and args.guid != guid) or (
                args.scripts and not script
            ):
                continue
            print(
                json.dumps(
                    {
                        "guid": guid,
                        "type": obj.get("Name"),
                        "script_sha256": script_sha256(script)[:12],
                        "length": len(script),
                        "xml": bool(obj.get("XmlUI")),
                        "path": path,
                    },
                    ensure_ascii=False,
                )
            )
        return
    if args.profile == "table":
        from .table_build import NAME, build_table, verify_table

        if args.command == "build" and (args.name != "SL-Auto" or any(
            getattr(args, key) for key in ("hello", "bundle", "xml", "hud", "hooks", "discard_face")
        )):
            raise ValueError("table profile owns the bundle, UI, object policy and save name")
        root = paths.private_dir()
        policy = load_save((root / "tts/table-policy.json").read_bytes())
        expected = paths.private_config()["paths"]["source_save_sha256"]
        out = (args.out or paths.private_path("tts_saves_out").with_name(NAME)).resolve()
        filename = NAME + ".json"
        if args.command == "build":
            if (out / filename).resolve() == source_file.resolve():
                raise ValueError("output would overwrite source save")
            output, manifest = build_table(source, expected, root, policy)
            publish(out, {filename: output, MANIFEST: dump_save(manifest)})
        else:
            manifest = load_save((out / MANIFEST).read_bytes())
            verify_table(source, (out / filename).read_bytes(), manifest, expected, root, policy)
        print(f"{args.command} OK  profile=table  build_id={manifest['build_id']}")
        return
    out = (args.out or paths.private_path("tts_saves_out")).resolve()
    if args.command == "build":
        locations = input_locations(args, out)
        inputs, files = read_inputs(out, locations, source)
        output, manifest = build(source, **inputs)
        if locations:
            manifest["inputs"] = locations
        artifacts = {SAVE: output}
        thumbnail = source_file.with_suffix(".png")
        if thumbnail.is_file():
            artifacts[THUMBNAIL] = thumbnail.read_bytes()
        artifacts[MANIFEST] = dump_save(manifest)
        protected = {p.resolve() for p in (source_file, thumbnail, *files)}
        if any((out / name).resolve() in protected for name in artifacts):
            raise ValueError("output would overwrite a build input")
        publish(out, artifacts)
    else:
        from .verify import verify

        manifest = load_save((out / MANIFEST).read_bytes())
        inputs, _ = read_inputs(out, manifest.get("inputs", {}), source)
        verify(source, (out / SAVE).read_bytes(), manifest, **inputs)
    print(
        f"{args.command} OK  build_id={manifest['build_id']}  modified={len(manifest['modified'])}"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sl-tts")
    commands = parser.add_subparsers(dest="command", required=True)
    builder = commands.add_parser("build")
    modes = builder.add_mutually_exclusive_group()
    modes.add_argument("--bundle", type=Path)
    modes.add_argument("--hello", action="store_true")
    for option in ("xml", "hooks", "hud", "out"):
        builder.add_argument("--" + option, type=Path)
    builder.add_argument("--name", default="SL-Auto")
    builder.add_argument(
        "--discard-face", choices=("down", "up", "keep"),
        help="orientation after discarding (default: up)",
    )
    verifier = commands.add_parser("verify")
    verifier.add_argument("--out", type=Path)
    for command in (builder, verifier):
        command.add_argument("--profile", choices=("legacy", "table"), default="legacy")
    commands.add_parser("board-map")
    commands.add_parser("hooks").add_subparsers(
        dest="operation", required=True
    ).add_parser("generate").add_argument("--out", type=Path)
    commands.add_parser("track-map").add_subparsers(dest="operation", required=True).add_parser("generate")
    inspect = commands.add_parser("inspect")
    inspect.add_argument(
        "--scripts", action="store_true", help="only list objects containing Lua"
    )
    inspect.add_argument("--guid")
    args = parser.parse_args(argv)
    try:
        run(args)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        ImportError,
        paths.PrivateDataMissing,
        StaleStage,
    ) as exc:
        print(f"sl-tts: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
