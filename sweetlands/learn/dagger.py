import argparse
import json
import shutil
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F

from sweetlands.agents.improvement import ImprovedAgent
from sweetlands.agents.portfolio import PortfolioAgent
from sweetlands.dash.metrics import MetricsWriter
from sweetlands.dash.sources import statistics
from sweetlands.engine import CHANCE
from sweetlands.engine.solo import SoloGame, SoloSpec
from sweetlands.eval.common import check_output, save_json
from sweetlands.ruleset import load_ruleset

from .checkpoint import CheckpointAgent, save
from .features import structure
from .model import Network, batch, bin_edges
from .plan_features import PlanEncoder, plan_hints


def collect(
    spec,
    jobs,
    encode,
    model,
    teacher_factory=None,
    rollout_factory=None,
    rollout_labels=0,
):
    games = [SoloGame(spec, seed, character=ch) for ch, seed, _ in jobs]
    teachers = [teacher_factory(p) for _, _, p in jobs] if teacher_factory else []
    improved = [rollout_factory(p) for _, _, p in jobs] if rollout_factory else []
    samples = [[] for _ in games]
    used = [Counter() for _ in games]
    agreement = Counter()
    decisions = [0] * len(games)
    while True:
        rows, indices = [], []
        for i, game in enumerate(games):
            while game.current_actor == CHANCE:
                game.sample_chance()
            if not game.is_terminal():
                rows.append(encode(game))
                indices.append(i)
        if not rows:
            break
        moves = (
            [int(p.argmax()) for p, _ in model.predict(rows)]
            if model
            else [None] * len(rows)
        )
        for i, row, move in zip(indices, rows, moves, strict=True):
            game = games[i]
            actions = row["actions"]
            decisions[i] += 1
            if teachers:
                base = teachers[i]
                phase = game.state.stack[-1].kind
                if improved and phase == "TURN" and improved[i].plan_id is None:
                    base.policy(game)
                    improved[i].plan_id = base.plan_id
                if (
                    improved
                    and phase == "TURN"
                    and len(actions) > 1
                    and used[i].total() < rollout_labels
                ):
                    share = (
                        game.state.round * rollout_labels + game.rules.rounds.count - 1
                    ) // game.rules.rounds.count
                    if used[i].total() < share:
                        base = improved[i]
                        used[i][phase] += 1
                label = base.select_game_action(game)
                j = int(np.searchsorted(actions, label))
                if j == len(actions) or actions[j] != label:
                    raise ValueError("teacher action is outside the student mask")
                if len(actions) > 1:
                    samples[i].append((row, j))
                    if move is not None:
                        agreement[phase, "total"] += 1
                        agreement[phase, "correct"] += move == j
                if move is None:
                    move = j
            game.apply(int(actions[move]))
    data, episodes = [], []
    for i, (game, (ch, seed, _)) in enumerate(zip(games, jobs, strict=True)):
        score = float(game.scores()[0])
        data.extend((row, choice, score) for row, choice in samples[i])
        episodes.append(
            {
                "character": ch,
                "seed": seed,
                "score": score,
                "decisions": decisions[i],
                "breakdown": game.score_breakdown(),
                "rollout_labels": used[i].total(),
            }
        )
    return data, episodes, agreement


def write_metrics(run, step, episodes, panel, **extra):
    scores = [row["score"] for row in episodes]
    characters = sorted({row["character"] for row in episodes})
    MetricsWriter(run).write(
        step=step,
        panel=panel,
        by_character={
            ch: float(np.mean([r["score"] for r in episodes if r["character"] == ch]))
            for ch in characters
        },
        **statistics(scores, {}),
        **extra,
    )


def fit(model, optimizer, data, rng, epochs, minibatch, *, slow=(), plans=None):
    if not data or min(epochs, minibatch) < 1:
        raise ValueError("expected examples and positive batch sizes")
    if (model.plan_head is not None) != (plans is not None):
        raise ValueError("conditional training requires sampled plan targets")
    if plans is not None and len(plans) != len(data):
        raise ValueError("expected one plan per example")
    slow = np.asarray(slow, dtype=np.intp)
    if plans is not None:
        plans = np.asarray(plans, dtype=np.int64)
    total = 0.0
    count = 0
    model.train()
    device = model.boundaries.device
    for _ in range(epochs):
        order = rng.permutation(len(data))
        batches = []
        for start in range(0, len(order), minibatch):
            batches.append(order[start : start + minibatch])
            if len(slow):
                batches.append(rng.choice(slow, size=len(batches[-1]), replace=True))
        for indices in batches:
            rows, choices, scores = zip(*(data[i] for i in indices), strict=True)
            x = batch(rows, device)
            logits, value, _, predicted = model._policy_value(x, return_plan=True)
            targets = (
                torch.as_tensor(scores, device=device, dtype=value.dtype) - model.center
            ) / model.scale
            loss = F.cross_entropy(
                logits, torch.tensor(choices, device=device)
            ) + 0.5 * F.smooth_l1_loss(value, targets)
            if plans is not None:
                target = torch.as_tensor(plans[indices], device=device)
                known = target >= 0
                if known.any():
                    loss = loss + F.cross_entropy(predicted[known], target[known])
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            total += float(loss.detach()) * len(rows)
            count += len(rows)
    model.eval()
    return total / count


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--ruleset", required=True, type=Path)
    p.add_argument("--portfolio", required=True, type=Path)
    p.add_argument("--panels", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument(
        "--selection", choices=("fixed", "hand", "simulate"), default="fixed"
    )
    p.add_argument("--games", nargs="+", type=int, default=[144, 72, 72, 72, 72])
    p.add_argument("--epochs", type=int, default=5)
    p.add_argument("--batch", type=int, default=96)
    p.add_argument("--parallel", type=int, default=12)
    p.add_argument("--dev-games", type=int, default=100)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--seconds", type=float, default=0.5)
    p.add_argument("--rollout-labels", type=int, default=5)
    p.add_argument("--expert-games", type=int, default=0)
    p.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    args = p.parse_args(argv)
    if (
        min(*args.games, args.epochs, args.batch, args.parallel, args.dev_games) < 1
        or len(args.games) < 2
    ):
        p.error("expected positive sizes and at least two iterations")
    if args.offset < 0 or args.rollout_labels < 1 or args.expert_games < 0:
        p.error("invalid seed offset or rollout label budget")
    config = json.loads(args.portfolio.read_bytes())
    panels = json.loads(args.panels.read_bytes())
    if "blind" in panels:
        p.error("an open train/dev panel is required")
    chars = list(config["fixed"])
    train_jobs = []
    schedule = args.games + ([args.expert_games] if args.expert_games else [])
    for i in range(sum(schedule)):
        ch = chars[i % len(chars)]
        train_jobs.append(
            (ch, panels["train"][ch][args.offset + i // len(chars)], i + args.seed)
        )
    dev_jobs = [
        (ch, seed, 0) for ch in chars for seed in panels["dev"][ch][: args.dev_games]
    ]
    if len(dev_jobs) != len(chars) * args.dev_games:
        p.error("insufficient dev games")
    check_output(args.ruleset, args.output)
    args.output.mkdir(parents=True, exist_ok=False)
    frozen = args.output / "ruleset"
    shutil.copytree(args.ruleset, frozen)
    shutil.copyfile(args.portfolio, args.output / "portfolio.json")
    save_json(
        args.output / "settings.json",
        {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
    )
    spec = SoloSpec(load_ruleset(frozen))
    torch.set_num_threads(1)
    torch.manual_seed(args.seed)
    if args.device == "cuda":
        cap = min(1.0, 6 * 1024**3 / torch.cuda.get_device_properties(0).total_memory)
        torch.cuda.set_per_process_memory_fraction(cap)
    rng = np.random.default_rng(args.seed)
    hints = plan_hints(config)
    encode = PlanEncoder(spec, hints)
    demo = SoloGame(spec, 0, character=chars[0])
    model = None
    data, history = [], []
    cursor = 0
    for iteration, count in enumerate(schedule):
        expert = iteration == len(args.games)
        slow = iteration >= len(args.games) - 1

        def teacher(seed):
            return PortfolioAgent(seed, config, selection=args.selection)

        def rollout(seed, iteration=iteration, expert=expert):
            prior = (
                CheckpointAgent(seed, path=args.output / f"student-{iteration - 1}.pt")
                if expert
                else None
            )
            return ImprovedAgent(
                seed,
                config,
                selection=args.selection,
                seconds=args.seconds,
                prior=prior,
                candidates=2 if expert else 4,
            )

        training = []
        agreement = Counter()
        for i in range(cursor, cursor + count, args.parallel):
            new, rows, acc = collect(
                spec,
                train_jobs[i : min(i + args.parallel, cursor + count)],
                encode,
                model,
                teacher,
                rollout if slow else None,
                args.rollout_labels,
            )
            data.extend(new)
            training.extend(rows)
            agreement.update(acc)
        cursor += count
        if model is None:
            scores = [r["score"] for r in training]
            bounds = list(map(float, bin_edges(scores)))
            center, scale = float(np.mean(scores)), max(1.0, float(np.std(scores)))
            model = Network(structure(spec), encode(demo), bounds, center, scale).to(
                args.device
            )
            optimizer = torch.optim.AdamW(model.parameters(), lr=0.0004)
        loss = fit(model, optimizer, data, rng, args.epochs, args.batch)
        info = {
            "algorithm": "dagger",
            "width": model.width,
            "center": model.center,
            "scale": model.scale,
            "boundaries": model.boundaries.tolist(),
            "ruleset_hash": spec.ruleset_hash,
            "signature": spec.signature,
            "simulations": 8,
            "candidates": 3,
            "shaping": False,
            "plan_hints": hints,
            "iteration": iteration,
            "seed": args.seed,
            "seed_panel": panels.get("sealed_sha256"),
            "characters": chars,
        }
        save(args.output / f"student-{iteration}.pt", model, info)
        evaluation = []
        for i in range(0, len(dev_jobs), args.parallel):
            _, rows, _ = collect(spec, dev_jobs[i : i + args.parallel], encode, model)
            evaluation.extend(rows)
        dev = {
            "episodes": evaluation,
            "mean": float(np.mean([r["score"] for r in evaluation])),
        }
        history.append(
            {
                "iteration": iteration,
                "examples": len(data),
                "teacher": "student_prior"
                if expert
                else "rollout"
                if slow
                else "portfolio",
                "loss": loss,
                "training": training,
                "dev": dev,
                "agreement": {
                    phase: [agreement[phase, "correct"], total]
                    for (phase, k), total in agreement.items()
                    if k == "total"
                },
                "peak_reserved": torch.cuda.max_memory_reserved()
                if args.device == "cuda"
                else 0,
            }
        )
        save_json(args.output / "iterations.json", history)
        write_metrics(args.output, iteration, evaluation, "dev", examples=len(data))
        print(iteration, len(data), dev["mean"], flush=True)


if __name__ == "__main__":
    main()
