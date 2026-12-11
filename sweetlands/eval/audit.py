import random
from dataclasses import asdict

import numpy as np

from sweetlands.engine import CHANCE

from .replay import Replay


class InvariantError(AssertionError):
    pass


class GameAudit:
    def __init__(self, game, make_game, seed, max_steps):
        self.game = game
        self.clone = game.clone()
        self.replay = make_game(seed)
        self.steps = 0
        self.max_steps = max_steps

    def check(self):
        game = self.game
        if np.any(game.observe(0)["resources"] < 0):
            raise InvariantError("negative resources")
        mask = game.legal_mask()
        if mask.shape != (len(game.layout),) or mask.dtype != np.bool_:
            raise InvariantError("invalid mask shape or type")
        actions = np.flatnonzero(mask).tolist()
        if actions != sorted(game.legal_actions()):
            raise InvariantError("mask differs from legal actions")
        if bool(actions) == game.is_terminal():
            raise InvariantError("terminal status disagrees with legal actions")
        if game.current_actor == CHANCE:
            outcomes = game.chance_outcomes()
            if sorted(a for a, _ in outcomes) != actions:
                raise InvariantError("chance outcomes differ from legal actions")
            weights = [p for _, p in outcomes]
            if not all(p > 0 for p in weights) or not np.isclose(sum(weights), 1):
                raise InvariantError("invalid chance probabilities")
        for action in actions:
            try:
                game.clone().apply(action)
            except Exception as exc:
                raise InvariantError(
                    f"masked action {action} raised {type(exc).__name__}: {exc}"
                ) from exc
        digest = game.state_hash()
        if self.clone.state_hash() != digest:
            raise InvariantError("clone hash mismatch")
        if self.replay.state_hash() != digest:
            raise InvariantError("seeded replay hash mismatch")
        if self.steps >= self.max_steps and not game.is_terminal():
            raise InvariantError("step limit reached before termination")
        return actions

    def advance(self, action):
        for game in (self.game, self.clone, self.replay):
            game.apply(action)
        self.steps += 1


def _drive(game, make_game, replay, max_steps, rng):
    try:
        audit = GameAudit(game, make_game, replay.seed, max_steps)
        index = 0
        while legal := audit.check():
            if rng is None:
                if index == len(replay.actions) or replay.actions[index] not in legal:
                    return
                action = replay.actions[index]
            else:
                if game.current_actor == CHANCE:
                    outcomes, weights = zip(*game.chance_outcomes(), strict=True)
                    action = rng.choices(outcomes, weights=weights)[0]
                else:
                    action = rng.choice(legal)
                replay.actions.append(action)
            audit.advance(action)
            index += 1
    except InvariantError:
        raise
    except Exception as exc:
        raise InvariantError(f"{type(exc).__name__}: {exc}") from exc


def _audit_result(game, make_game, replay, max_steps, rng=None):
    try:
        _drive(game, make_game, replay, max_steps, rng)
    except InvariantError as exc:
        return {"type": type(exc).__name__, "message": str(exc)}
    return None


def _create(make_game, seed):
    try:
        return make_game(seed)
    except Exception as exc:
        raise InvariantError(
            f"game creation raised {type(exc).__name__}: {exc}"
        ) from exc


def check_trace(make_game, replay, max_steps, *, source_hash=None):
    if replay.config.get("stage") == "creation":
        if replay.ruleset_hash != source_hash:
            raise ValueError("replay source ruleset hash mismatch")
        try:
            _create(make_game, replay.seed)
        except InvariantError as exc:
            return {"type": type(exc).__name__, "message": str(exc)}
        return None
    return _audit_result(replay.initial_game(make_game), make_game, replay, max_steps)


def minimize(actions, reproduces):
    actions = list(actions)
    if reproduces([]):
        return []
    parts = 2
    while len(actions) >= 2:
        width = (len(actions) + parts - 1) // parts
        for start in range(0, len(actions), width):
            shorter = actions[:start] + actions[start + width :]
            if reproduces(shorter):
                actions = shorter
                parts = max(2, parts - 1)
                break
        else:
            if width == 1:
                break
            parts = min(len(actions), parts * 2)
    return actions


def fuzz_game(job, factories, max_steps, source_hash):
    character, seed = job
    make_game = factories[character]
    try:
        game = _create(make_game, seed)
    except InvariantError as exc:
        record = Replay(
            source_hash, {"character": character, "stage": "creation"}, seed, []
        )
        failure = {"type": type(exc).__name__, "message": str(exc)}
    else:
        record = Replay.capture(game, seed, [], character=character)
        failure = _audit_result(game, make_game, record, max_steps, random.Random(seed))
    if failure is not None:

        def reproduces(actions):
            candidate = Replay(record.ruleset_hash, record.config, seed, actions)
            return (
                check_trace(make_game, candidate, max_steps, source_hash=source_hash)
                == failure
            )

        original_steps = len(record.actions)
        reproducible = reproduces(record.actions)
        if reproducible:
            record.actions = minimize(record.actions, reproduces)
        return {
            **asdict(record),
            "max_steps": max_steps,
            "failure": failure,
            "original_steps": original_steps,
            "reproduced": reproducible,
        }
    return None
