"""Compute pack-cluster intervals; no assumption that every PDF field is independent."""

import argparse
import json
from math import comb
from pathlib import Path
import random


def lower_exact(k, n):
    """One-sided 95% exact binomial lower bound for independent case outcomes."""
    if not k:
        return 0.0
    lo, hi = 0.0, 1.0
    for _ in range(55):
        p = (lo + hi) / 2
        tail = sum(comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k, n + 1))
        if tail < 0.05:
            lo = p
        else:
            hi = p
    return (lo + hi) / 2


def summarize(rows, key):
    """Bootstrap whole shipment packs with replacement, not individual fields."""
    pairs = [(r["scored_counts"][key]["correct"], r["scored_counts"][key]["total"]) for r in rows]
    correct, total = map(sum, zip(*pairs))
    rng = random.Random(752843)
    boot = []
    for _ in range(10000):
        x, y = map(sum, zip(*rng.choices(pairs, k=len(pairs))))
        boot.append(x / y)
    return dict(
        correct=correct,
        total=total,
        accuracy=correct / total,
        pack_bootstrap_lower_95=sorted(boot)[499],
    )


def scores(cli, api):
    packs = cli["packs"]
    return {
        "metrics": {
            k: {
                label: summarize(block, k)
                for label, block in {
                    "all": packs,
                    "text_or_adversarial": [p for p in packs if not p["scan"]],
                    "scan": [p for p in packs if p["scan"]],
                }.items()
                if block
            }
            for k in ("classification", "critical", "fields")
        },
        "routing_lower_95_iid": lower_exact(api["routing_matches"], api["packs"]),
        "note": "Uncertainty is conditional on these synthetic pack families; it does not bound production accuracy. Bootstrap is degenerate for perfect synthetic scores.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cli", type=Path)
    parser.add_argument("api", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            scores(
                json.loads(args.cli.read_text(encoding="utf-8")),
                json.loads(args.api.read_text(encoding="utf-8"))["summary"],
            ),
            indent=2,
        )
    )
