from collections import Counter
from time import perf_counter

import numpy as np

from .portfolio import PortfolioAgent, terminal_sample


class TerminalSearch:
    def __init__(
        self,
        seed,
        *,
        seconds=0.5,
        candidates=4,
        samples=8,
        frames=("TURN",),
        prior=None,
    ):
        self.rng = np.random.default_rng(seed)
        if not np.isfinite(seconds) or seconds <= 0 or min(candidates, samples) < 2:
            raise ValueError(
                "expected positive time and at least two candidates and samples"
            )
        self.seconds = seconds
        self.candidates = candidates
        self.samples = samples
        self.frames = frozenset(frames)
        self.prior = prior
        self.stats = Counter()

    def select(self, game, policy):
        deadline = perf_counter() + self.seconds
        if hasattr(policy, "for_sample"):
            policy = policy.for_sample(None, deadline)
        if game.state.stack[-1].kind not in self.frames:
            return (self.prior or policy).select_game_action(game)
        if self.prior is None:
            active = policy.ranked_actions(game)[: self.candidates]
        else:
            first = policy.select_game_action(game)
            ranked = self.prior.ranked_actions(game)
            active = [first, *(a for a in ranked if a != first)][: self.candidates]
        if len(active) == 1:
            return active[0]
        self.stats["roots"] += 1
        first = active[0]
        totals = dict.fromkeys(active, 0.0)
        visits = 0
        repeats = 1
        while len(active) > 1 and visits < self.samples:
            for _ in range(min(repeats, self.samples - visits)):
                seed = self.rng.integers(2**63 - 1)
                scores = {}
                for action in active:
                    score = terminal_sample(
                        game, policy, seed, action, deadline, self.stats
                    )
                    if score is None:
                        self.stats["deadlines"] += 1
                        break
                    scores[action] = score
                self.stats["rollouts"] += len(scores)
                if len(scores) != len(active):
                    if not visits and len(scores) >= 2:
                        active = sorted(scores, key=scores.get, reverse=True)
                    elif not visits:
                        self.stats["fallbacks"] += 1
                    self.stats["changed"] += int(active[0] != first)
                    return active[0]
                for action, score in scores.items():
                    totals[action] += score
                visits += 1
                active.sort(key=totals.get, reverse=True)
            if len(active) > 2:
                active = active[: (len(active) + 1) // 2]
            repeats *= 2
        self.stats["changed"] += int(active[0] != first)
        return active[0]


class ImprovedAgent(PortfolioAgent):
    def __init__(self, seed, config=None, *, base=None, selection="fixed", **limits):
        if (base is None) == (config is None):
            raise ValueError("supply one base policy or portfolio configuration")
        self.base = base
        if base is None:
            super().__init__(seed, config, selection=selection)
        else:
            self.rng = np.random.default_rng(seed)
            self.plan_id = None
        self.search = TerminalSearch(self.rng, **limits)
        self.stats = self.search.stats

    def policy(self, game):
        return self.base if self.base is not None else super().policy(game)

    def select_game_action(self, game):
        return self.search.select(game, self.policy(game))
