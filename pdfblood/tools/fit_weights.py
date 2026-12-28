"""Fits the weights of a score in src/ to labelled examples: COLUMN_WEIGHTS, JOIN_WEIGHTS and TITLE_WEIGHTS.

  fit_weights.py EXAMPLES.jsonl [--ridge 0.3] [--folds 5]

One example per line: {"publisher": "...", "document": "...", "label": 0 or 1, "weight": 1.0, "measures": [1.0, ...]},
the measures in the order in which the score lists them, the constant 1 first. Prints the weights and, for each fold, how
well those fitted to the other publishers do on it: documents of one publisher look alike, so they never stand on both
sides.

Where the examples behind the weights in src/ came from; neither the pages nor the examples are part of this repository:

  - columns and paragraphs: the tags that public bodies of the United States, the United Kingdom, the European Union and
    Australia put into 670 of their own documents, found through the open crawl CC-MAIN-2021-31;
  - titles: the same tags in 200 of them; pages of DocLayNet 1.2 (CDLA-Permissive-1.0) and of opendataloader-bench and
    DP-Bench (Apache-2.0, MIT); public documents, documents made for the purpose, and 216 pages drawn at random from the
    public web, whose titles an AI marked for this.

What is taken from a page is a label and the measures, numbers such as the size of a line against the text around it.

Needs numpy.
"""

import argparse
import hashlib
import json

import numpy as np


def chance(z: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-np.clip(z, -30, 30)))


def fit(x: np.ndarray, y: np.ndarray, w: np.ndarray, ridge: float) -> np.ndarray:
    """Logistic regression by Newton's method; large weights cost, except that of the constant."""
    b = np.zeros(x.shape[1])
    cost = np.full(x.shape[1], ridge)
    cost[0] = 1e-3
    for _ in range(40):
        p = chance(x @ b)
        slope = x.T @ (w * (p - y)) + cost * b
        curve = (x * (w * p * (1 - p) + 1e-9)[:, None]).T @ x + np.diag(cost)
        step = np.linalg.solve(curve, slope)
        b -= step
        if np.abs(step).max() < 1e-6:
            break
    return b


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("examples")
    parser.add_argument("--ridge", type=float, default=0.3)
    parser.add_argument("--folds", type=int, default=5)
    o = parser.parse_args()
    with open(o.examples, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    x = np.array([r["measures"] for r in rows], float)
    y = np.array([r["label"] for r in rows], float)
    w = np.array([r.get("weight", 1.0) for r in rows], float)
    fold = np.array([int(hashlib.sha256(r["publisher"].encode()).hexdigest(), 16) % o.folds for r in rows])
    for k in range(o.folds):
        here = fold == k
        if not here.any() or here.all():
            continue
        p = np.clip(chance(x[here] @ fit(x[~here], y[~here], w[~here], o.ridge)), 0.001, 0.999)
        loss = -np.average(y[here] * np.log(p) + (1 - y[here]) * np.log(1 - p), weights=w[here])
        right = np.average((p > 0.5) == y[here], weights=w[here])
        print(f"fold {k}: {here.sum()} examples, loss {loss:.4f}, right {right:.3f}")
    print("[" + ", ".join(f"{v:.2f}" for v in fit(x, y, w, o.ridge)) + "]")


if __name__ == "__main__":
    main()
