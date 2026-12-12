from sweetlands.engine import CHANCE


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
