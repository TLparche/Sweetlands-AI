from collections import defaultdict

import numpy as np

from sweetlands.agents.portfolio import remaining_distances
from sweetlands.engine import CHANCE
from sweetlands.engine.solo import SoloGame


def decision_states(game):
    while not game.is_terminal():
        if game.current_actor == CHANCE:
            game.sample_chance()
        else:
            yield game


def trajectory(spec, character, seed, policy):
    game = SoloGame(spec, seed, character=character)
    track = spec.index["tracks"][spec.settings.industry]
    gates = [pos for pos, level in spec.levels[track].items() if level.gate]
    states, actions = [], []
    for board in decision_states(game):
        if board.state.stack[-1].kind == "TURN" and len(board.legal_actions()) > 1:
            pos = board.position(spec.settings.industry)
            distance = remaining_distances(board)[: len(spec.ports)]
            states.append(
                (
                    len(actions),
                    board.state.round,
                    sum(pos >= gate for gate in gates),
                    int((distance == 0).sum()),
                    int((distance == 1).any()),
                )
            )
        move = int(policy.select_game_action(board))
        actions.append(move)
        board.apply(move)
    return {
        "character": character,
        "seed": seed,
        "actions": actions,
        "turns": states,
        "score": float(game.scores()[0]),
        "state_hash": game.state_hash(),
    }


def sample_turns(episodes, budget, seed):
    if budget < 0:
        raise ValueError("negative label budget")
    rng = np.random.default_rng(seed)
    rounds = defaultdict(lambda: defaultdict(list))
    for i, ep in enumerate(episodes):
        for step, rnd, *stage in ep["turns"]:
            rounds[rnd][tuple(stage)].append((i, step))

    def interleave(groups):
        for group in groups:
            rng.shuffle(group)
        while groups:
            rng.shuffle(groups)
            for group in groups:
                yield group.pop()
            groups = [group for group in groups if group]

    queues = [list(interleave(list(groups.values()))) for groups in rounds.values()]
    selected = [[] for _ in episodes]
    for index in range(max(map(len, queues), default=0)):
        rng.shuffle(queues)
        for queue in queues:
            if budget == 0:
                return selected
            if index < len(queue):
                i, step = queue[index]
                selected[i].append(step)
                budget -= 1
    return selected


def label_trajectory(spec, episode, turns, teacher, search):
    turns = set(turns)
    before = search.stats.copy()
    game = SoloGame(spec, episode["seed"], character=episode["character"])
    labels = []
    for step, board in enumerate(decision_states(game)):
        policy = teacher.policy(board)
        if len(board.legal_actions()) > 1:
            slow = step in turns
            if slow:
                if board.state.stack[-1].kind != "TURN":
                    raise ValueError("expected a turn to label")
                fallbacks = search.stats["fallbacks"]
                roots = search.stats["roots"]
                action = search.select(board, policy)
                slow = (
                    search.stats["roots"] > roots
                    and search.stats["fallbacks"] == fallbacks
                )
            else:
                action = policy.select_game_action(board)
            labels.append(
                (
                    step,
                    int(action),
                    slow,
                    teacher.plan_id,
                    board.state.stack[-1].kind,
                    board.state.round,
                )
            )
        game.apply(episode["actions"][step])
    if game.state_hash() != episode["state_hash"]:
        raise ValueError("student trajectory diverged during labeling")
    return dict(episode, labels=labels, search=dict(search.stats - before))


def examples(spec, episode, encode):
    game = SoloGame(spec, episode["seed"], character=episode["character"])
    labels = {
        step: (action, slow, plan)
        for step, action, slow, plan, _, _ in episode["labels"]
    }
    for step, board in enumerate(decision_states(game)):
        if step in labels:
            row = encode(board)
            action, slow, plan = labels[step]
            choice = int(np.searchsorted(row["actions"], action))
            if choice >= len(row["actions"]) or row["actions"][choice] != action:
                raise ValueError("teacher action is outside the student mask")
            yield (row, choice, episode["score"]), slow, plan
        board.apply(episode["actions"][step])
    if (
        game.state_hash() != episode["state_hash"]
        or game.scores()[0] != episode["score"]
    ):
        raise ValueError("student trajectory diverged during training")
