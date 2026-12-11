from functools import partial
from pathlib import Path

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule

from sweetlands.engine import Game, GameSpec
from sweetlands.eval.audit import GameAudit
from sweetlands.ruleset import load_ruleset

TOY = Path(__file__).parent / "fixtures" / "ruleset_toy"
make_game = partial(Game, GameSpec(load_ruleset(TOY)))


class LegalGame(RuleBasedStateMachine):
    @initialize(seed=st.integers(0, 2**32 - 1))
    def start(self, seed):
        self.audit = GameAudit(make_game(seed), make_game, seed, max_steps=128)

    @invariant()
    def inspect(self):
        self.legal = self.audit.check()

    @rule(data=st.data())
    def move(self, data):
        if self.legal:
            self.audit.advance(data.draw(st.sampled_from(self.legal)))

    def teardown(self):
        while legal := self.audit.check():
            self.audit.advance(legal[0])


TestLegalGame = LegalGame.TestCase
TestLegalGame.settings = settings(
    max_examples=24, stateful_step_count=40, deadline=None
)
