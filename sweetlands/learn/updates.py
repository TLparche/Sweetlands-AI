import numpy as np
import torch
from torch.nn import functional as F

from .model import batch


def gae(values, terminal_reward, lam=0.95):
    rewards = np.zeros(len(values), dtype=np.float32)
    rewards[-1:] = terminal_reward
    return _advantages(values, rewards, lam)


def _advantages(values, rewards, lam=0.95):
    adv = np.zeros(len(values), dtype=np.float32)
    following = carried = 0.0
    for i in reversed(range(len(values))):
        carried = rewards[i] + following - values[i] + lam * carried
        adv[i] = carried
        following = values[i]
    return adv


def score_targets(ep, center, scale):
    terminal = (ep.score - center) / scale
    potentials = np.zeros(len(ep.rows) + 1, dtype=np.float32)
    if ep.potentials:
        potentials[:-1] = (np.asarray(ep.potentials) - center) / scale
    rewards = np.diff(potentials)
    rewards[-1] += terminal
    return rewards, terminal - potentials[:-1]


def update(model, optimizer, episodes, mode, rng, epochs=2, minibatch=48):
    device = model.boundaries.device
    data = []
    for ep in episodes:
        rewards, outcomes = score_targets(ep, model.center, model.scale)
        advantages = _advantages(ep.values, rewards)
        for i, row in enumerate(ep.rows):
            data.append(
                (
                    row,
                    ep.choices[i],
                    ep.log_probs[i],
                    advantages[i],
                    advantages[i] + ep.values[i],
                    ep.targets[i],
                    ep.score,
                    outcomes[i],
                )
            )
    mean, std = np.mean([x[3] for x in data]), np.std([x[3] for x in data])
    total_loss, examples = 0.0, 0
    for _ in range(epochs):
        order = rng.permutation(len(data))
        for start in range(0, len(data), minibatch):
            samples = [data[j] for j in order[start : start + minibatch]]
            rows, indices, old, adv, returns, targets, scores, outcomes = zip(
                *samples, strict=True
            )
            x = batch(rows, device)
            logits, value, hist, expected = model(x)
            chosen = (
                torch.arange(len(samples), device=device),
                torch.as_tensor(indices, device=device),
            )
            logp = logits.log_softmax(-1)
            finite_log = logp.masked_fill(x["actions"] < 0, 0.0)
            entropy = -(logp.exp() * finite_log).sum(-1).mean()
            s = torch.tensor(scores, dtype=torch.float32, device=device)
            normalized = (s - model.center) / model.scale
            hist_loss = F.cross_entropy(
                hist[chosen], torch.bucketize(s, model.boundaries)
            )
            regression = F.smooth_l1_loss(expected[chosen], normalized)
            if mode == "ppo":
                weights = (torch.as_tensor(adv, device=device) - float(mean)) / max(
                    float(std), 1.0e-6
                )
                ratio = (logp[chosen] - torch.as_tensor(old, device=device)).exp()
                policy = -torch.minimum(
                    ratio * weights, ratio.clamp(0.8, 1.2) * weights
                ).mean()
                critic_target = torch.as_tensor(
                    np.asarray(returns, np.float32), device=device
                )
            elif mode == "exit":
                teacher = np.zeros(tuple(logp.shape), dtype=np.float32)
                trained = 0
                for i, target in enumerate(targets):
                    if target is not None:
                        teacher[i, : len(target)] = target
                        trained += 1
                policy = -(
                    torch.as_tensor(teacher, device=device) * finite_log
                ).sum() / max(1, trained)
                critic_target = torch.as_tensor(np.asarray(outcomes), device=device)
            else:
                policy = -logp[chosen].mean()
                critic_target = torch.as_tensor(np.asarray(outcomes), device=device)
            loss = (
                policy
                + 0.5 * F.smooth_l1_loss(value, critic_target)
                + 0.5 * hist_loss
                + 0.5 * regression
                - (0.01 * entropy if mode == "ppo" else 0.0)
            )
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            total_loss += float(loss.detach()) * len(samples)
            examples += len(samples)
    return total_loss / examples
