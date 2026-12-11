import random

from sweetlands.engine import CHANCE


class RandomAgent:
    def __init__(self, seed):
        self.rng = random.Random(seed)

    def select_action(self, state):
        return self.rng.choice(state.legal_actions())


def _best(actions, evaluate, rng):
    values = [evaluate(action) for action in actions]
    best = max(values)
    return rng.choice(
        [a for a, value in zip(actions, values, strict=True) if value == best]
    )


class GreedyAgent(RandomAgent):
    def select_action(self, state):
        def value(action):
            child = state.clone()
            child.apply(action)
            return child.scores()[0]

        return _best(state.legal_actions(), value, self.rng)


class RolloutAgent(RandomAgent):
    def __init__(self, seed, k=1):
        super().__init__(seed)
        if k < 1:
            raise ValueError("rollouts per action must be positive")
        self.k = k

    def _playout(self, state):
        while not state.is_terminal():
            if state.current_actor == CHANCE:
                actions, weights = zip(*state.chance_outcomes(), strict=True)
                action = self.rng.choices(actions, weights=weights)[0]
            else:
                action = self.rng.choice(state.legal_actions())
            state.apply(action)
        return float(state.scores()[0])

    def select_action(self, state):
        actions = state.legal_actions()

        def value(action):
            child = state.clone()
            child.apply(action)
            return sum(self._playout(child.clone()) for _ in range(self.k)) / self.k

        return _best(actions, value, self.rng)
