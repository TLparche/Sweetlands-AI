import numpy as np


def rank_awards(values, tile, policy, neutral_ties):
    result = []
    for value in values:
        ahead = [n for n in values if n > value]
        if tile.neutral > value or (
            tile.neutral == value and neutral_ties == "neutral_first"
        ):
            ahead.append(tile.neutral)
        rank = len(set(ahead)) if policy.ties == "dense" else len(ahead)
        result.append(tile.rank_vp[rank] if rank < len(tile.rank_vp) else 0)
    return result


def finish_tiles(game):
    s, spec = game.state, game.spec
    policy = spec.policies["final_ranking"]
    score = spec.index["score_kinds"][spec.settings.score]
    for i in np.flatnonzero(s.final_tiles):
        tile = game.rules.final_tiles[i]
        values = [game.quantity(p, tile.metric) for p in range(game.players)]
        s.tile_scores[:, i] = rank_awards(
            values, tile, policy, game.procedure.neutral_ties
        )
    s.points[:, score] += s.tile_scores.sum(axis=1)
    for i in np.flatnonzero(s.owners >= 0):
        s.points[s.owners[i], score] += game.rules.milestones[i].vp
