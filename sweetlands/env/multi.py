from sweetlands.engine import CHANCE, TERMINAL


class MultiEnv:
    def __init__(self, make_game, seed=0):
        self.make_game = make_game
        self.reset(seed)

    def reset(self, seed=0):
        self.game = self.make_game(seed)
        if not 2 <= self.game.players <= 4:
            raise ValueError("expected two to four players")

    @property
    def current_actor(self):
        return self.game.current_actor

    @property
    def agent_selection(self):
        return self.current_actor

    @property
    def agents(self):
        return [] if self.game.is_terminal() else list(range(self.game.players))

    def agent_iter(self):
        while self.current_actor != TERMINAL:
            yield self.current_actor

    def legal_mask(self):
        return self.game.legal_mask()

    def legal_actions(self):
        return self.game.legal_actions()

    def chance_outcomes(self):
        return self.game.chance_outcomes()

    def is_terminal(self):
        return self.game.is_terminal()

    def scores(self):
        return self.game.scores()

    def observe(self, player):
        return self.game.observe(player)

    def apply(self, action):
        self.game.apply(action)

    def step(self, action):
        if action is None and self.current_actor == CHANCE:
            self.game.sample_chance()
        else:
            self.apply(action)

    def clone(self):
        other = object.__new__(type(self))
        other.make_game = self.make_game
        other.game = self.game.clone()
        return other
