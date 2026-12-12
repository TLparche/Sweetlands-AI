import numpy as np
import torch
from test_agents_portfolio import config, turn
from test_engine_solo_rules import synthetic

from sweetlands.agents.portfolio import PortfolioAgent
from sweetlands.engine.solo import SoloGame, SoloSpec
from sweetlands.learn.checkpoint import CheckpointRolloutAgent, restore, save
from sweetlands.learn.dagger import collect, fit
from sweetlands.learn.features import structure
from sweetlands.learn.model import Network
from sweetlands.learn.plan_features import PlanEncoder, plan_hints


def test_student_moves_teacher_labels_and_checkpoint(tmp_path):
    torch.set_num_threads(1)
    cfg = config()
    for plan in cfg["plans"].values():
        for stage in plan["rounds"]:
            stage.update(income=1, progress=1, advance=1)
    spec = SoloSpec(synthetic())
    hints = plan_hints(cfg)
    encode = PlanEncoder(spec, hints)
    game = SoloGame(spec, 9)
    torch.manual_seed(0)
    model = Network(structure(spec), encode(game), [-1, 10], 0, 10, width=16)
    teacher = lambda seed: PortfolioAgent(seed, cfg)
    jobs = [("guest", 9, 42), ("guest", 11, 51)]
    data, episodes, agreement = collect(spec, jobs, encode, model, teacher)
    _, alone, _ = collect(spec, jobs, encode, model)
    assert data and all(
        a["breakdown"] == b["breakdown"] for a, b in zip(episodes, alone, strict=True)
    )
    assert {score for _, _, score in data} == {r["score"] for r in episodes}
    assert sum(v for (_, key), v in agreement.items() if key == "total") == len(data)
    assert all(0 <= j < len(row["actions"]) for row, j, _ in data)
    assert np.isfinite(
        fit(
            model,
            torch.optim.Adam(model.parameters()),
            data,
            np.random.default_rng(4),
            1,
            16,
        )
    )
    info = {
        "signature": spec.signature,
        "ruleset_hash": spec.ruleset_hash,
        "plan_hints": hints,
        "width": 16,
        "boundaries": [-1, 10],
        "center": 0,
        "scale": 10,
    }
    path = tmp_path / "student.pt"
    save(path, model, info)
    other, enc, _ = restore(path, game, "cpu")
    assert np.allclose(
        other.predict([enc(game)])[0][0], model.predict([encode(game)])[0][0]
    )
    root = turn()
    before = root.state_hash()
    search = CheckpointRolloutAgent(3, path=path, seconds=0.2)
    assert search.select_game_action(root) in root.legal_actions()
    assert search.stats["roots"] == 1
    assert root.state_hash() == before
