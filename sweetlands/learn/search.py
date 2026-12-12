from dataclasses import dataclass, field
from time import perf_counter

import numpy as np

from sweetlands.engine import CHANCE

SEARCH_FRAMES = {"TURN", "BUILD", "PLACE_ROAD", "PLACE_TERRAIN", "DRAW_PICK"}
SEARCH_CHOICES = {"from_hand", "search", "tech", "support", "mixed"}


def searchable(game):
    top = game.state.stack[-1]
    return top.kind in SEARCH_FRAMES or (
        top.kind == "PROCEDURE_CHOICE" and top.params[0] in SEARCH_CHOICES
    )


def softmax(scores):
    weights = np.exp(scores - scores.max())
    return weights / weights.sum()


@dataclass
class Node:
    actions: np.ndarray
    prior: np.ndarray
    value: float
    children: dict = field(default_factory=dict)

    def __post_init__(self):
        self.visits = np.zeros(len(self.actions), dtype=np.int32)
        self.total = np.zeros(len(self.actions), dtype=np.float64)

    def improved_logits(self):
        seen = self.visits > 0
        q = np.divide(
            self.total, self.visits, out=np.zeros_like(self.total), where=seen
        )
        if seen.any():
            weights = softmax(self.prior[seen])
            n = self.visits.sum()
            mixed = (self.value + n * np.dot(weights, q[seen])) / (1 + n)
            q[~seen] = mixed
        else:
            q.fill(self.value)
        return self.prior + (1 + self.visits.max()) * (q - q.mean())

    def select(self):
        return int(
            (
                softmax(self.improved_logits()) - self.visits / (1 + self.visits.sum())
            ).argmax()
        )


def public_clone(game):
    child = game.clone()
    if hasattr(child.state, "deck_top"):
        child.state.deck_top.fill(-1)
    return child


def transition(game, action, rng, stats):
    game.apply(int(action))
    stats["search_transitions"] += 1
    outcomes = []
    while game.current_actor == CHANCE:
        choices, probabilities = zip(*game.chance_outcomes(), strict=True)
        outcome = int(rng.choice(choices, p=probabilities))
        frame = game.state.stack[-1]
        hidden = frame.kind == "PROCEDURE_CHANCE" and frame.params[0] == "shuffle"
        game.apply_chance(outcome)
        stats["search_transitions"] += 1
        if hidden:
            game.state.deck_top.fill(-1)
        else:
            outcomes.append(outcome)
    return tuple(outcomes)


def backup(path, value):
    for node, i in path:
        node.visits[i] += 1
        node.total[i] += value


def gumbel_search(
    game,
    row,
    prediction,
    encode,
    infer,
    rng,
    stats,
    center,
    scale,
    simulations=32,
    candidates=8,
    max_depth=8,
    deadline=None,
):
    if simulations < 2 or candidates < 2 or max_depth < 1:
        raise ValueError("invalid search budget")
    root = Node(row["actions"], *prediction)
    noise = rng.gumbel(size=len(root.actions))
    k = min(candidates, len(root.actions))
    while k > 2 and k * int(np.ceil(np.log2(k))) > simulations:
        k -= 1
    active = np.argsort(-(root.prior + noise), kind="stable")[:k]
    remaining = simulations
    while len(active) > 1 and remaining >= len(active):
        stages = int(np.ceil(np.log2(len(active))))
        repeats = max(1, remaining // (stages * len(active)))
        for _ in range(repeats):
            if deadline is not None and perf_counter() >= deadline:
                stats["fallbacks"] += 1
                return int(root.prior.argmax()), softmax(root.prior)
            pending = []
            for first in active:
                child = public_clone(game)
                stats["clones"] += 1
                node, i, path = root, int(first), []
                for depth in range(max_depth):
                    path.append((node, i))
                    outcome = transition(child, node.actions[i], rng, stats)
                    if child.is_terminal():
                        backup(path, (float(child.scores()[0]) - center) / scale)
                        break
                    key = (i, outcome)
                    existing = node.children.get(key)
                    if existing is None:
                        pending.append((node, key, path, encode(child)))
                        break
                    if depth + 1 == max_depth:
                        backup(path, existing.value)
                        break
                    node, i = existing, existing.select()
            if pending:
                rows = [item[-1] for item in pending]
                predictions = infer(rows)
                stats["leaves"] += len(rows)
                for (parent, key, path, leaf), pred in zip(
                    pending, predictions, strict=True
                ):
                    parent.children[key] = Node(leaf["actions"], *pred)
                    backup(path, pred[1])
            remaining -= len(active)
        rank = root.improved_logits() + noise
        active = active[
            np.argsort(-rank[active], kind="stable")[: (len(active) + 1) // 2]
        ]
    return int(active[0]), softmax(root.improved_logits())
