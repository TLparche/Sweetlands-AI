from collections import Counter

import numpy as np
import pytest
import torch
from test_engine_solo_rules import synthetic

from sweetlands.engine import CHANCE
from sweetlands.engine.solo import SoloGame, SoloSpec
from sweetlands.learn.features import Encoder, structure
from sweetlands.learn.model import Network, batch, bin_edges
from sweetlands.learn.rollout import Episode
from sweetlands.learn.search import gumbel_search
from sweetlands.learn.updates import gae, update


@pytest.fixture
def bundle():
    torch.set_num_threads(1)
    torch.manual_seed(11)
    spec = SoloSpec(synthetic())
    game = SoloGame(spec, 19)
    encode = Encoder(spec)
    row = encode(game)
    net = Network(structure(spec), row, bin_edges([-10, 12, 303]), 0.0, 10.0, width=16)
    return game, encode, net


def test_shape_mask_and_layout(bundle):
    game, encode, net = bundle
    row = encode(game)
    assert row["cells"].shape[0] == len(game.spec.hexes)
    assert len(row["roads"]) == len(game.spec.edges)
    assert len(row["cards"]) == len(game.spec.rules.cards)
    assert len(row["slots"]) == len(game.spec.slots)
    assert len(row["frames"]) == len(game.state.stack)
    for action in range(len(game.layout)):
        assert game.layout.encode(*game.layout.decode(action)) == action
    single = {**row, "actions": row["actions"][:1]}
    x = batch([row, single], "cpu")
    logits, values, hist, expected = net(x)
    assert values.shape == (2,) and expected.shape == logits.shape
    assert hist.shape == (*logits.shape, len(net.boundaries) + 1)
    probs = torch.softmax(logits, -1)
    flat = torch.zeros((2, len(game.layout)))
    flat.scatter_add_(1, x["actions"].clamp_min(0), probs)
    assert flat[1, single["actions"][0]].item() == 1
    assert not flat[0, ~torch.tensor(game.legal_mask())].any()
    assert probs[1, 1:].sum().item() == 0


def test_histogram_thresholds(bundle):
    game, encode, net = bundle
    bins = torch.bucketize(torch.tensor([250.0, 251.0, 300.0, 301.0]), net.boundaries)
    assert bins[0] + 1 == bins[1]
    assert bins[2] + 1 == bins[3]
    row = encode(game)
    (actions,) = net.action_predictions([row])
    assert np.array_equal(actions["actions"], row["actions"])
    assert np.isclose(actions["policy"].sum(), 1)
    assert np.allclose(actions["histogram"].sum(-1), 1)
    assert np.allclose(actions["histogram"][:, bins[1] :].sum(-1), actions["gt250"])
    assert np.all(actions["gt300"] <= actions["gt250"])
    assert actions["score"].shape == actions["actions"].shape


def test_one_ppo_update(bundle):
    game, encode, net = bundle
    row = encode(game)
    logp, v = net.predict([row])[0]
    ep = Episode(
        "x", 0, [row, row], [0, 0], [logp[0]] * 2, [v] * 2, [None] * 2, score=13.0
    )
    before = net.hist.weight.clone()
    loss = update(
        net,
        torch.optim.Adam(net.parameters()),
        [ep],
        "ppo",
        np.random.default_rng(4),
        epochs=1,
    )
    assert np.isfinite(loss)
    assert not torch.equal(before, net.hist.weight)
    assert np.allclose(gae([0.2, 0.4], 1.0, 1.0), [0.8, 0.6])


def test_search_legal_hidden_order_and_parent(bundle):
    game, encode, net = bundle
    fork = game.clone()
    fork.state.deck_top[0] = 0
    fork.state.rng.random(8)
    row = encode(game)
    assert all(np.array_equal(v, encode(fork)[k]) for k, v in row.items())
    p, other = net.predict([row, encode(fork)])
    assert np.allclose(p[0], other[0])
    outcomes = []
    for state in (game, fork):
        before = state.state_hash()
        stats = Counter()
        i, target = gumbel_search(
            state,
            row,
            p,
            encode,
            net.predict,
            np.random.default_rng(13),
            stats,
            0.0,
            10.0,
            8,
            2,
        )
        assert row["actions"][i] in game.legal_actions()
        assert np.isclose(target.sum(), 1)
        assert state.state_hash() == before
        assert stats["clones"] > 0
        outcomes.append((i, target))
    assert outcomes[0][0] == outcomes[1][0]
    assert np.allclose(outcomes[0][1], outcomes[1][1])
    for _ in range(512):
        if game.current_actor == CHANCE:
            assert sum(p for _, p in game.chance_outcomes()) == pytest.approx(1.0)
            break
        game.apply(game.legal_actions()[0])
    else:
        pytest.fail("expected a chance decision")


def pytest_generate_tests(metafunc):
    if "gpu_device" not in metafunc.fixturenames:
        return
    metafunc.config.addinivalue_line("markers", "gpu: requires a CUDA device")
    marks = [pytest.mark.gpu]
    if "gpu" not in metafunc.config.option.markexpr:
        marks.append(pytest.mark.skip(reason="select CUDA checks with -m gpu"))
    metafunc.parametrize("gpu_device", [pytest.param("cuda", marks=marks)])


def test_cuda_forward_backward(bundle, gpu_device):
    if not torch.cuda.is_available():
        pytest.skip("CUDA unavailable")
    game, encode, net = bundle
    model = net.to(gpu_device)
    logits, values, hist, expected = model(batch([encode(game)], gpu_device))
    (values.sum() + hist.sum() + expected.sum() + logits.sum()).backward()
    assert torch.isfinite(model.policy.weight.grad).all()
