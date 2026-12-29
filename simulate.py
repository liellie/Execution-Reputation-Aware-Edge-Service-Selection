"""Paired open-loop simulation of three serial workers."""

import argparse
import csv
import heapq
import json
import random
from collections import defaultdict
from pathlib import Path
from statistics import mean

from erip import DEADLINES, Budget, Router
from ewma import ContinuousEWMA

CLASSES = ("desktop", "video", "interactive", "inference", "batch")
CONDITIONS = (("even", 350), ("video", 350), ("infer", 375), ("even", 180))
POLICIES = {
    "ERIP-F": Router,
    "EWMA-CC48": ContinuousEWMA,
    "ERIP-A": lambda profile, prior: Router(profile, prior, adaptive=True),
}
CALIBRATION = Path(__file__).parent / "data" / "calibration.json"


def plan(seed, mix, rate, clean=False):
    """Return initial link delays and a fixed 60 s arrival plan."""
    n = rate * 60
    rng = random.Random(seed)
    labels = list(range(5)) * (n // 5)
    rng.shuffle(labels)
    if mix != "even":
        # A separate generator preserves the fault and timing streams across mixes.
        labels = [{"video": 1, "infer": 3}[mix]] * (n // 2) + list(range(5)) * (n // 10)
        random.Random(379 * seed).shuffle(labels)
    links = [5, 18, 32]
    rng.shuffle(links)
    samples = random.Random(seed * 617 + 37)
    events = []
    until, phase = -1, 0
    for i, h in enumerate(labels):
        slot = i - i % 20 if i % 20 < 5 else i + rng.uniform(-0.15, 0.15)
        us = round(slot * 1e6 / rate)
        if us >= until:
            until = us + rng.randint(350000, 1150000)
            phase += 1
            faults = [rng.randrange(3) for _ in CLASSES]
        extra = 5 if phase % 2 else (8 if rng.random() < 0.75 else 0)
        path = links if us < 30000000 else links[1:] + links[:1]
        events.append(
            (us, h, faults[h], 0 if clean else extra, path, samples.randrange(16))
        )
    return links, events


def simulate(events, links, data, method):
    prior = [u + v for u, v in zip(links, data["rtt"])]
    router = POLICIES[method](data["profile"], prior)
    budget = Budget(prior)
    bases = data["bases"]
    end = [0.0] * 3
    replies = []
    counts = [[0] * 4 for _ in CLASSES]

    def receive(now):
        while replies and replies[0][0] <= now:
            _, _, h, j, key, s, rt = heapq.heappop(replies)
            budget.release(bases[h], j, s)
            router.feedback(h, j, key, s, rt)

    for i, (us, h, site, extra, path, k) in enumerate(events):
        t = us / 1000
        receive(t)
        row = counts[h]
        row[0] += 1
        if not budget.allow(h, bases[h]):
            row[2] += 1
            continue
        j, key = router.choose(h, t, bases[h])
        budget.add(bases[h], j)
        # Only the simulator sees the actual queue and the slowdown label.
        service, residual = data["samples"][h][j][k]
        s = service / 1e6 + (extra if site == j else 0)
        end[j] = t + max(0.0, end[j] - t) + s
        rt = end[j] - t + residual / 1e6 + path[j]
        heapq.heappush(replies, (t + rt, i, h, j, key, s, rt))
        row[1 if rt <= DEADLINES[h] else 3] += 1
    receive(float("inf"))
    assert not router.pending and not any(router.timeline)
    return dict(zip(("all", *CLASSES), [list(map(sum, zip(*counts))), *counts]))


def run(seeds, methods, clean, output):
    data = json.loads(CALIBRATION.read_text())
    rates = defaultdict(list)
    with output.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "mode",
                "seed",
                "mix",
                "rate",
                "method",
                "group",
                "n",
                "hit",
                "reject",
                "late",
            ]
        )
        for seed in seeds:
            for mix, rate in CONDITIONS:
                links, events = plan(seed, mix, rate, clean)
                for method in methods:
                    for group, v in simulate(events, links, data, method).items():
                        assert v[0] == sum(v[1:])
                        writer.writerow(
                            [
                                "clean" if clean else "nominal",
                                seed,
                                mix,
                                rate,
                                method,
                                group,
                                *v,
                            ]
                        )
                        rates[method, group, seed].append(100 * v[1] / v[0])
    print("Policy       Overall  Interactive  Inference  (%)")
    for method in methods:
        values = [
            mean(mean(rates[method, g, s]) for s in seeds)
            for g in ("all", "interactive", "inference")
        ]
        print(f"{method:12s} {values[0]:6.2f} {values[1]:11.2f} {values[2]:10.2f}")
    for g in ("all", "interactive", "inference"):
        delta = mean(
            mean(rates["ERIP-F", g, s]) - mean(rates["EWMA-CC48", g, s]) for s in seeds
        )
        print(f"{g}: ERIP-F minus EWMA-CC48 {delta:+.4f} pp")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--full",
        action="store_true",
        help="Run all 24 seeds instead of the first seed.",
    )
    parser.add_argument(
        "--adaptive", action="store_true", help="Include ERIP-A in the same plans."
    )
    parser.add_argument(
        "--clean", action="store_true", help="Disable injected slowdowns."
    )
    parser.add_argument("--output", type=Path, default=Path("counts.csv"))
    args = parser.parse_args()
    methods = list(POLICIES) if args.adaptive else list(POLICIES)[:2]
    run(range(73101, 73125 if args.full else 73102), methods, args.clean, args.output)
