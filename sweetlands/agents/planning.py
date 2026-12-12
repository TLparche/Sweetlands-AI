from collections import Counter
from time import perf_counter

import numpy as np

from .simulation import public_clone, transition


def leaf_score(game):
    score = float(game.scores()[0])
    if game.is_terminal():
        return score
    s = game.state
    remaining = game.rules.rounds.count - s.round
    usable = max(0, int(s.hand[0].sum()) - game.rules.rounds.hand_floor[s.round - 1])
    income = np.sqrt(1 + np.maximum(s.income[0], 0)).sum()
    stock = np.log1p(np.maximum(s.resources[0], 0)).sum()
    progress = (
        (s.terrain[0] >= 0).sum() + (s.buildings[0] >= 0).sum() + s.tracks[0].sum()
    )
    passes = remaining + int(not s.passed[0])
    if s.stack[-1].kind == "TURN":
        probe = game.clone()
        probe.apply(probe.layout.encode("pass"))
        score += passes * (float(probe.scores()[0]) - score)
    horizon = min(1, remaining + usable)
    return score + remaining * (income + 2) + horizon * (stock + progress) + usable


class LookaheadAgent:
    def __init__(self, seed, *, seconds=0.1, depth=10, samples=3, rollout=None):
        if not np.isfinite(seconds) or min(seconds, depth, samples) <= 0:
            raise ValueError("expected positive search limits")
        self.seconds = seconds
        self.depth = depth
        self.samples = samples
        self.rollout = rollout
        self.rng = np.random.default_rng(seed)
        self.stats = Counter()

    def _evaluate(self, game, action):
        first = action
        child = public_clone(game)
        for _ in range(self.depth):
            transition(child, action, self.rng, self.stats)
            if (
                child.is_terminal()
                or child.state.round != game.state.round
                or child.state.stack[-1].kind == "TURN"
                or child.state.passed[0]
            ):
                break
            if self.rollout is not None:
                action = self.rollout.select_game_action(child)
            else:
                options = child.legal_actions()
                proceed = [i for i in options if child.layout.decode(i)[0] != "stop"]
                action = self.rng.choice(proceed or options)
        value = leaf_score(child)
        if game.layout.decode(first)[0] == "convert":
            value -= 1.0
        return value

    def select_game_action(self, game):
        deadline = perf_counter() + self.seconds
        actions = game.legal_actions()
        frame = game.state.stack[-1]
        if frame.kind == "TURN" and frame.free_used:
            actions = [a for a in actions if game.layout.decode(a)[0] != "convert"]
        if len(actions) == 1:
            return actions[0]
        active = self.rng.permutation(len(actions))
        totals = np.zeros(len(actions))
        visits = np.zeros(len(actions), dtype=int)
        for _ in range(self.samples):
            for idx in active:
                totals[idx] += self._evaluate(game, actions[idx])
                visits[idx] += 1
                if perf_counter() >= deadline:
                    self.stats["deadlines"] += 1
                    break
            measured = active[visits[active] > 0]
            ranked = measured[
                np.argsort(-totals[measured] / visits[measured], kind="stable")
            ]
            active = ranked[: (len(ranked) + 1) // 2]
            if len(active) == 1 or perf_counter() >= deadline:
                break
        return actions[active[0]]
