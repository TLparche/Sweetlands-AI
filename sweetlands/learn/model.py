import numpy as np
import torch
from torch import nn


def batch(rows, device):
    arrays = {}
    for key in rows[0]:
        if key in ("frames", "actions", "action_facts"):
            length = max(len(row[key]) for row in rows)
            shape = (len(rows), length, *rows[0][key].shape[1:])
            dtype = np.float32 if key == "action_facts" else np.int64
            data = np.full(shape, -1 if key == "actions" else 0, dtype=dtype)
            for i, row in enumerate(rows):
                data[i, : len(row[key])] = row[key]
        else:
            data = np.stack([row[key] for row in rows])
        arrays[key] = torch.as_tensor(data, device=device)
    return arrays


def bin_edges(scores):
    low, high = np.quantile(scores, [0.01, 0.99])
    grid = np.linspace(min(low, 250), max(high, 301), 39)
    return sorted(set(np.floor(grid) + 0.5) | {250.5, 300.5})


def mlp(in_size, width, out_size):
    return nn.Sequential(
        nn.Linear(in_size, width), nn.SiLU(), nn.Linear(width, out_size)
    )


def signed_log(x):
    return x.sign() * x.abs().log1p()


class Network(nn.Module):
    def __init__(self, geometry, example, boundaries, center, scale, width=96, plans=0):
        super().__init__()
        for key in (
            "incidence",
            "xy",
            "card_meta",
            "slot_meta",
            "action_parts",
            "targets",
        ):
            self.register_buffer(key, torch.as_tensor(geometry[key]))
        self.register_buffer(
            "boundaries", torch.tensor(boundaries, dtype=torch.float32)
        )
        self.center, self.scale, self.width = float(center), float(scale), width
        self.symbol = nn.Embedding(2048, width, padding_idx=0)
        self.character = nn.Embedding(geometry["characters"], width)
        self.cell = nn.Linear(example["cells"].shape[-1] + 2, width)
        self.edge = nn.Linear(1, width)
        self.graph = nn.ModuleList([mlp(width * 2, width, width) for _ in range(2)])
        self.card = nn.Linear(example["cards"].shape[-1], width)
        self.card_id = nn.Embedding(max(1, len(self.card_meta)), width)
        self.slot = nn.Linear(1, width)
        self.frame = mlp(width + 4, width, width)
        self.vector = mlp(example["vector"].size, width, width)
        self.global_net = mlp(width * 5, width * 2, width)
        self.action = mlp(width * 3, width * 2, width)
        self.action_facts = (
            nn.Linear(example["action_facts"].shape[-1], width, bias=False)
            if "action_facts" in example
            else None
        )
        self.policy = nn.Linear(width, 1)
        self.score = nn.Linear(width, 1)
        self.hist = nn.Linear(width, len(boundaries) + 1)
        self.value = mlp(width, width, 1)
        self.plan_head = nn.Linear(width, plans) if plans else None
        self.plan_context = nn.Linear(plans, width, bias=False) if plans else None

    def _policy_value(self, x, *, return_plan=False):
        b = len(x["actions"])
        xy = self.xy.expand(b, -1, -1)
        h = self.cell(signed_log(torch.cat((x["cells"], xy), -1)))
        e = self.edge(x["roads"].unsqueeze(-1))
        to_edge = self.incidence / self.incidence.sum(1, keepdim=True).clamp_min(1)
        to_cell = self.incidence.T / self.incidence.sum(0)[:, None].clamp_min(1)
        for update in self.graph:
            e = e + torch.matmul(to_edge, h)
            h = h + update(torch.cat((h, torch.matmul(to_cell, e)), -1))
        c = self.card(signed_log(x["cards"])) + self.symbol(self.card_meta).mean(1)
        c = c + self.card_id.weight[: c.shape[1]]
        visible = (x["cards"][:, :, :2].sum(-1) > 0).unsqueeze(-1)
        cards = (c * visible).sum(1) / visible.sum(1).clamp_min(1)
        s = self.slot(x["slots"].unsqueeze(-1)) + self.symbol(self.slot_meta).mean(1)
        f = x["frames"]
        frame = self.frame(
            torch.cat(
                (self.symbol(f[:, :, :2]).sum(2), signed_log(f[:, :, 2:].float())), -1
            )
        )
        valid = f[:, :, :1] != 0
        stack = (frame * valid).sum(1) / valid.sum(1).clamp_min(1) + frame[:, 0]
        global_vec = self.vector(signed_log(x["vector"]))
        global_vec = (
            global_vec + self.character(x["character"]) + self.symbol(x["phase"])
        )
        state = self.global_net(
            torch.cat(
                (
                    global_vec,
                    cards,
                    stack,
                    h.sum(1) / max(1, h.shape[1]),
                    s.sum(1) / max(1, s.shape[1]),
                ),
                -1,
            )
        )
        ids = x["actions"].clamp_min(0)
        plan = None
        if self.plan_head is not None:
            plan = self.plan_head(state)
            state = state + self.plan_context(plan.softmax(-1))
        tokens = torch.cat((state[:, None] * 0, h, e, c, s), 1)
        target = tokens.gather(
            1, self.targets[ids].unsqueeze(-1).expand(-1, -1, self.width)
        )
        parts = self.symbol(self.action_parts[ids]).sum(2)
        if self.action_facts is not None:
            parts = parts + self.action_facts(signed_log(x["action_facts"]))
        act = self.action(
            torch.cat((state[:, None].expand_as(parts), parts, target), -1)
        )
        logits = self.policy(act).squeeze(-1).masked_fill(x["actions"] < 0, -torch.inf)
        outputs = logits, self.value(state).squeeze(-1), act
        return (*outputs, plan) if return_plan else outputs

    def forward(self, x):
        logits, value, act = self._policy_value(x)
        return logits, value, self.hist(act), self.score(act).squeeze(-1)

    @torch.inference_mode()
    def predict(self, rows):
        logits, values, _ = self._policy_value(batch(rows, self.boundaries.device))
        policy = logits.log_softmax(-1).cpu().numpy()
        return [
            (p[: len(row["actions"])].copy(), float(v))
            for p, row, v in zip(policy, rows, values.cpu().tolist(), strict=True)
        ]

    @torch.inference_mode()
    def action_predictions(self, rows):
        inputs = batch(rows, self.boundaries.device)
        logits, _, hist, expected = self(inputs)
        masses = hist.softmax(-1)
        first, second = torch.bucketize(
            self.boundaries.new_tensor([251, 301]), self.boundaries
        ).tolist()
        columns = {
            "policy": logits.softmax(-1),
            "score": expected * self.scale + self.center,
            "histogram": masses,
            "gt250": masses[..., first:].sum(-1),
            "gt300": masses[..., second:].sum(-1),
        }
        arrays = {name: value.cpu().numpy() for name, value in columns.items()}
        return [
            {
                "actions": row["actions"].copy(),
                **{k: v[i, : len(row["actions"])].copy() for k, v in arrays.items()},
            }
            for i, row in enumerate(rows)
        ]
