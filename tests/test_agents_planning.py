from test_engine_solo_rules import synthetic

from sweetlands.agents.planning import LookaheadAgent
from sweetlands.engine.solo import SoloGame


def test_budgeted_search_is_legal_and_independent_of_hidden_order():
    game = SoloGame(synthetic(), 42)
    alternate = game.clone()
    alternate.state.deck_top[0] = 0
    alternate.state.rng.random(11)
    choices = []
    for state in (game, alternate):
        previous = state.state_hash()
        agent = LookaheadAgent(17, seconds=10, samples=2)
        choices.append(agent.select_game_action(state))
        assert choices[-1] in state.legal_actions()
        assert state.state_hash() == previous
        assert agent.stats["search_transitions"] > 0
    assert choices[0] == choices[1]
