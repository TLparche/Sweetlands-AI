import gymnasium as gym
import numpy as np
from gymnasium import spaces
from gymnasium.error import ResetNeeded

from sweetlands.engine import CHANCE

from .observation import ObservationEncoder


class SearchState:
    def __init__(self, game):
        self._game = game

    @property
    def current_actor(self):
        return self._game.current_actor

    def clone(self):
        return SearchState(self._game.clone())

    def legal_actions(self):
        return self._game.legal_actions()

    def legal_mask(self):
        return self._game.legal_mask()

    def observe(self, player=0):
        return self._game.observe(player)

    def apply(self, action):
        self._game.apply(action)

    def chance_outcomes(self):
        return self._game.chance_outcomes()

    def scores(self):
        return self._game.scores()

    def is_terminal(self):
        return self._game.is_terminal()


class SoloEnv(gym.Env):
    def __init__(
        self,
        make_game,
        *,
        expose_chance=False,
        reward_mode="terminal",
        flat=False,
        phases=(),
    ):
        if reward_mode not in ("terminal", "delta"):
            raise ValueError("unknown reward mode")
        self.make_game = make_game
        self.expose_chance = expose_chance
        self.reward_mode = reward_mode
        example = make_game(0)
        if example.players != 1:
            raise ValueError("expected one player")
        self.signature = example.spec.signature
        self.encoder = ObservationEncoder(
            example.spec, example.observe(0), phases=phases, flat=flat
        )
        self.observation_space = self.encoder.space
        self.action_space = spaces.Discrete(len(example.layout))
        self._game = None

    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        if seed is None:
            seed = int(self.np_random.integers(np.iinfo(np.int64).max))
        game = self.make_game(seed)
        if game.players != 1 or game.spec.signature != self.signature:
            raise ValueError("game factory changed the environment specification")
        self._game = game
        return self._observe_after_chance()

    def _observe_after_chance(self):
        game = self._game
        chance_actions = []
        while not self.expose_chance and game.current_actor == CHANCE:
            chance_actions.append(game.sample_chance())
        obs = game.observe(0)
        mask = game.legal_mask() if game.current_actor == CHANCE else obs["action_mask"]
        return self.encoder.encode(obs), {
            "action_mask": mask,
            "current_actor": game.current_actor,
            "chance_actions": tuple(chance_actions),
        }

    def step(self, action):
        game = self._game
        if game is None or game.is_terminal():
            raise ResetNeeded("reset before taking another step")
        before = float(game.scores()[0]) if self.reward_mode == "delta" else 0.0
        game.apply(action)
        observation, info = self._observe_after_chance()
        terminal = game.is_terminal()
        reward = 0.0
        if terminal or self.reward_mode == "delta":
            reward = float(game.scores()[0]) - before
        return observation, reward, terminal, False, info

    def search_state(self):
        if self._game is None:
            raise ResetNeeded("reset before starting a search")
        return SearchState(self._game.clone())
