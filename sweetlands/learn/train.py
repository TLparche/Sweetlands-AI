import argparse
import hashlib
import json
import math
import shutil
import subprocess
from collections import Counter
from itertools import pairwise
from pathlib import Path
from time import perf_counter

import numpy as np

from sweetlands.dash.metrics import MetricsWriter
from sweetlands.engine.solo import SoloGame, SoloSpec
from sweetlands.eval.common import save_json
from sweetlands.paths import private_dir
from sweetlands.ruleset import load_ruleset, ruleset_hash
from sweetlands.ruleset.stage import effective_dir

from .features import Encoder, structure
from .seeds import panels
from .server import DeviceMonitor, Rollouts


def main(argv=None):
    parser = argparse.ArgumentParser(description="Train a solo policy")
    parser.add_argument("algorithm", choices=("ppo", "exit"))
    parser.add_argument("--run", required=True)
    budget = parser.add_mutually_exclusive_group(required=True)
    budget.add_argument("--hours", type=float)
    budget.add_argument("--initial-only", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--games-per-worker", type=int, default=2)
    parser.add_argument("--demo-games", type=int, default=24)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--initial", type=Path)
    parser.add_argument("--score-reference", type=Path)
    parser.add_argument("--teacher-config", type=Path)
    parser.add_argument("--ruleset", type=Path)
    parser.add_argument("--characters", nargs="+")
    parser.add_argument("--shaping", action="store_true")
    parser.add_argument("--device", default="cuda", choices=("cuda", "cpu"))
    parser.add_argument("--simulations", type=int, default=32)
    parser.add_argument("--candidates", type=int, default=8)
    args = parser.parse_args(argv)
    if (
        min(args.workers, args.games_per_worker, args.demo_games) < 1
        or (
            args.hours is not None
            and (args.hours <= 0 or not math.isfinite(args.hours))
        )
        or (args.initial_only and args.initial)
        or (args.initial and (args.score_reference or args.teacher_config))
        or args.seed < 0
        or min(args.simulations, args.candidates) < 2
    ):
        parser.error("invalid training budget")
    if not args.run or args.run in (".", "..") or Path(args.run).name != args.run:
        parser.error("expected one run directory name")
    train(args)
    return 0


def train(args):
    import torch

    from .checkpoint import restore, save
    from .model import Network, bin_edges
    from .updates import update

    torch.set_num_threads(1)
    torch.manual_seed(args.seed)
    rng = np.random.default_rng(args.seed)
    root = private_dir()
    directory = args.ruleset
    if directory is None and args.initial is not None:
        saved_rules = args.initial.parent / "ruleset"
        if saved_rules.is_dir():
            directory = saved_rules
    directory = directory or effective_dir(root)
    rules = load_ruleset(directory)
    stage_hash = ruleset_hash(rules)
    spec = SoloSpec(rules)
    game = SoloGame(spec, 0)
    chars = args.characters or sorted(spec.index["characters"])
    if len(set(chars)) != len(chars) or set(chars) - spec.index["characters"].keys():
        raise ValueError("unknown or duplicate character")
    if args.device == "cuda":
        cap = min(1.0, 6 * 1024**3 / torch.cuda.get_device_properties(0).total_memory)
        torch.cuda.set_per_process_memory_fraction(cap)
    view = panels(root / "runs", chars)
    run = root / "runs" / args.run
    run.mkdir(exist_ok=False)
    frozen = run / "ruleset"
    frozen.mkdir()
    for section in directory.glob("*.json"):
        shutil.copyfile(section, frozen / section.name)
    frozen_rules = load_ruleset(frozen)
    if (
        ruleset_hash(frozen_rules) != stage_hash
        or SoloSpec(frozen_rules).signature != spec.signature
    ):
        raise ValueError("rules changed during run initialization")
    writer = MetricsWriter(run)
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent, text=True
    ).strip()
    config = {
        "simulations": args.simulations,
        "candidates": args.candidates,
        "shaping": args.shaping,
    }
    train_offset = args.demo_games
    phase_seed = np.random.SeedSequence(args.seed).generate_state(2)
    teacher = {}
    teacher_info = {"teacher": "greedy"}
    if args.teacher_config:
        raw = args.teacher_config.read_bytes()
        profile = json.loads(raw)
        if set(chars) - profile["characters"].keys():
            raise ValueError("teacher profile lacks a selected character")
        (run / "teacher.json").write_bytes(raw)
        teacher = {"teacher_profile": profile}
        teacher_info = {
            "teacher": "strategy",
            "teacher_sha256": hashlib.sha256(raw).hexdigest(),
        }

    def jobs(mode, start, count):
        result = []
        for index in range(start, start + count):
            ch = chars[index % len(chars)]
            offset = index // len(chars)
            seeds = view["train"][ch]
            game_seed = seeds[(offset + args.seed * 8191) % len(seeds)]
            policy_seed = int(
                np.random.SeedSequence([int(phase_seed[0]), index]).generate_state(1)[0]
            )
            job_config = config | teacher if mode == "imitate" else config
            result.append((mode, ch, game_seed, policy_seed, job_config))
        return result

    with Rollouts(frozen, args.workers) as workers:
        if args.initial:
            model, _, info = restore(args.initial, game, args.device)
            if (
                info["algorithm"] != "imitation"
                or info["seed_panel"] != view["sealed_sha256"]
            ):
                raise ValueError("initial checkpoint or seed panel differs")
            if args.demo_games != info["demo_games"] or chars != info["characters"]:
                raise ValueError("initial demonstration budget or characters differ")
            if bool(info.get("shaping")) != args.shaping:
                raise ValueError("initial and training value targets differ")
            info = dict(info)
        else:
            demos, _ = workers.collect(jobs("imitate", 0, args.demo_games))
            scores = [ep.score for ep in demos]
            if args.score_reference:
                reference = json.loads(args.score_reference.read_bytes())
                if (
                    reference["signature"] != spec.signature
                    or reference["seed_panel"] != view["sealed_sha256"]
                ):
                    raise ValueError("score reference and training panel differ")
                bounds = reference["boundaries"]
                center, scale = reference["center"], reference["scale"]
                if (
                    not math.isfinite(center)
                    or not math.isfinite(scale)
                    or scale <= 0
                    or not bounds
                    or not all(map(math.isfinite, bounds))
                    or any(a >= b for a, b in pairwise(bounds))
                ):
                    raise ValueError("invalid score reference")
            else:
                bounds = list(map(float, bin_edges(scores)))
                center, scale = float(np.mean(scores)), max(1.0, float(np.std(scores)))
            model = Network(
                structure(spec), Encoder(spec)(game), bounds, center, scale
            ).to(args.device)
            init_loss = update(
                model,
                torch.optim.AdamW(model.parameters(), lr=0.0003),
                demos,
                "imitate",
                rng,
                epochs=3,
            )
            info = dict(
                algorithm="imitation",
                width=model.width,
                boundaries=bounds,
                center=center,
                scale=scale,
                demo_games=len(demos),
                characters=chars,
                demo_decisions=sum(len(ep.rows) for ep in demos),
                init_loss=init_loss,
                ruleset_hash=spec.ruleset_hash,
                stage_hash=stage_hash,
                signature=spec.signature,
                commit=commit,
                seed_panel=view["sealed_sha256"],
                init_seed=args.seed,
                **teacher_info,
                **config,
            )
            save(run / "initial.pt", model, info)
            if args.initial_only:
                save_json(run / "initial.json", info)
                return
            del demos
        config.update(center=model.center, scale=model.scale)
        info.update(
            algorithm=args.algorithm,
            commit=commit,
            stage_hash=stage_hash,
            training_seed=args.seed,
            workers=args.workers,
            games_per_worker=args.games_per_worker,
            parameters=sum(p.numel() for p in model.parameters()),
            **config,
        )
        optimizer = torch.optim.AdamW(model.parameters(), lr=0.00025)
        games = decisions = updates = 0
        total = Counter()
        start = perf_counter()
        with DeviceMonitor() as monitor:
            while perf_counter() - start < args.hours * 3600:
                cycle = perf_counter()
                episodes, service = workers.collect(
                    jobs(
                        args.algorithm,
                        train_offset + games,
                        args.workers * args.games_per_worker,
                    ),
                    model,
                )
                sampled = perf_counter()
                model.train()
                loss = update(model, optimizer, episodes, args.algorithm, rng)
                model.eval()
                duration = perf_counter() - cycle
                counts = sum((ep.stats for ep in episodes), Counter())
                n = sum(len(ep.rows) for ep in episodes)
                games += len(episodes)
                decisions += n
                updates += 1
                total.update(counts)
                total.update(service)
                scores = np.array([ep.score for ep in episodes])
                q = np.quantile(scores, [0.1, 0.5, 0.9])
                samples = monitor.samples[:]
                gpu = float(np.mean([r[0] for r in samples])) if samples else None
                memory = (
                    torch.cuda.max_memory_reserved() / 2**20
                    if args.device == "cuda"
                    else 0.0
                )
                writer.write(
                    step=decisions,
                    games=games,
                    mean=float(scores.mean()),
                    p10=float(q[0]),
                    p50=float(q[1]),
                    p90=float(q[2]),
                    gt250=float(np.mean(scores > 250)),
                    gt300=float(np.mean(scores > 300)),
                    by_character={
                        ch: float(
                            np.mean([ep.score for ep in episodes if ep.character == ch])
                        )
                        for ch in chars
                        if any(ep.character == ch for ep in episodes)
                    },
                    loss=loss,
                    seconds=perf_counter() - start,
                    decisions_per_second=n / duration,
                    games_per_second=len(episodes) / duration,
                    leaves_per_second=counts["leaves"] / duration,
                    gpu_active_percent=gpu,
                    gpu_reserved_mib=memory,
                    collection_seconds=sampled - cycle,
                    update_seconds=duration - (sampled - cycle),
                    **counts,
                    **service,
                )
                info.update(
                    games=games,
                    decisions=decisions,
                    updates=updates,
                    elapsed=perf_counter() - start,
                    counts=dict(total),
                    gpu_active_percent=gpu,
                    gpu_reserved_mib=memory,
                    system_gpu_peak_mib=max((r[1] for r in samples), default=None),
                    gpu_samples=len(samples),
                )
                save(run / "checkpoint.pt", model, info)
                save_json(run / "training.json", info)
                print(
                    json.dumps({"games": games, "decisions": decisions, "loss": loss}),
                    flush=True,
                )


if __name__ == "__main__":
    main()
