"""Exact machine unlearning with SISA (Sharded, Isolated, Aggregated) training.

Deleting a file is not enough: a model trained on it can still "remember" it.
Retraining the whole model on every deletion request is too slow. SISA splits
users into shards and trains one fully isolated model per shard (its own
vocabulary and weights). To forget a user, only the shard that saw their data
is retrained without it, so the result is exactly the model you would have had
if their data was never there.

Each shard is TF-IDF + a linear SVM. Shards are combined by averaging their
class probabilities (softmax over the SVM scores).
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.svm import LinearSVC


@dataclass(frozen=True)
class Example:
    rid: str
    user: str
    text: str
    label: str


def shard_of(user: str, n_shards: int) -> int:
    return int(hashlib.sha256(user.encode()).hexdigest(), 16) % n_shards


def _softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


class Shard:
    def __init__(self, C: float = 1.0):
        self.C = C
        self.vec: TfidfVectorizer | None = None
        self.clf: LinearSVC | None = None
        self.rids: set[str] = set()
        self.fit_seconds = 0.0

    def fit(self, examples: list[Example]) -> "Shard":
        t = time.perf_counter()
        self.rids = {e.rid for e in examples}
        labels = {e.label for e in examples}
        if len(labels) < 2:
            self.vec, self.clf = None, None
        else:
            self.vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1)
            X = self.vec.fit_transform([e.text for e in examples])
            self.clf = LinearSVC(C=self.C, random_state=0).fit(X, [e.label for e in examples])
        self.fit_seconds = time.perf_counter() - t
        return self

    def proba(self, texts: list[str], classes: list[str]) -> np.ndarray | None:
        if self.clf is None:
            return None
        scores = self.clf.decision_function(self.vec.transform(texts))
        if scores.ndim == 1:  # binary LinearSVC returns one column
            scores = np.stack([-scores, scores], axis=1)
        full = np.full((len(texts), len(classes)), -np.inf)
        idx = {c: i for i, c in enumerate(classes)}
        for j, c in enumerate(self.clf.classes_):
            full[:, idx[c]] = scores[:, j]
        return _softmax(full)

    def margins(self, texts: list[str], labels: list[str]) -> np.ndarray | None:
        """SVM margin of the true label: its score minus the best other score.

        Training examples tend to sit beyond the margin (> 1); unseen ones less
        so. That gap is what a membership attack exploits. A label this shard
        never saw gets -1.
        """
        if self.clf is None:
            return None
        scores = self.clf.decision_function(self.vec.transform(texts))
        if scores.ndim == 1:
            scores = np.stack([-scores, scores], axis=1)
        col = {c: j for j, c in enumerate(self.clf.classes_)}
        out = np.full(len(texts), -1.0)
        for i, lab in enumerate(labels):
            j = col.get(lab)
            if j is None:
                continue
            row = scores[i]
            other = np.max(np.delete(row, j)) if row.size > 1 else 0.0
            out[i] = row[j] - other
        return out

    def fingerprint(self) -> str:
        h = hashlib.sha256()
        h.update(",".join(sorted(self.rids)).encode())
        if self.clf is not None:
            h.update(np.ascontiguousarray(self.clf.coef_).tobytes())
            h.update(np.ascontiguousarray(self.clf.intercept_).tobytes())
        return h.hexdigest()


class SISAModel:
    def __init__(self, classes: list[str], n_shards: int = 5, C: float = 1.0):
        self.classes = list(classes)
        self.n_shards = n_shards
        self.C = C
        self.shards = [Shard(C) for _ in range(n_shards)]
        self.data: list[list[Example]] = [[] for _ in range(n_shards)]

    # ---- training ------------------------------------------------------
    def fit(self, examples: list[Example]) -> "SISAModel":
        self.data = [[] for _ in range(self.n_shards)]
        for e in examples:
            self.data[shard_of(e.user, self.n_shards)].append(e)
        for s in range(self.n_shards):
            self.shards[s] = Shard(self.C).fit(self.data[s])
        return self

    @property
    def fit_seconds(self) -> float:
        return sum(s.fit_seconds for s in self.shards)

    # ---- inference -----------------------------------------------------
    def predict_proba(self, texts: list[str]) -> np.ndarray:
        probs = [p for s in self.shards if (p := s.proba(texts, self.classes)) is not None]
        return np.mean(probs, axis=0)

    def predict(self, texts: list[str]) -> list[str]:
        return [self.classes[i] for i in self.predict_proba(texts).argmax(axis=1)]

    def losses(self, texts: list[str], labels: list[str]) -> np.ndarray:
        """Per-example cross-entropy on the true label. Low loss = the model knows it well."""
        p = self.predict_proba(texts)
        idx = {c: i for i, c in enumerate(self.classes)}
        true = p[np.arange(len(labels)), [idx[l] for l in labels]]
        return -np.log(np.clip(true, 1e-12, 1.0))

    def margins(self, texts: list[str], labels: list[str]) -> np.ndarray:
        """Average true-label margin over shards (the membership signal)."""
        ms = [m for s in self.shards if (m := s.margins(texts, labels)) is not None]
        return np.mean(ms, axis=0)

    # ---- unlearning ----------------------------------------------------
    def contains(self, rid: str) -> bool:
        return any(rid in s.rids for s in self.shards)

    def forget(self, rids: set[str]) -> dict:
        """Remove the given records and retrain only the shards that held them."""
        touched = [s for s in range(self.n_shards) if self.shards[s].rids & rids]
        before = {s: self.shards[s].fingerprint() for s in touched}
        t = time.perf_counter()
        for s in touched:
            self.data[s] = [e for e in self.data[s] if e.rid not in rids]
            self.shards[s] = Shard(self.C).fit(self.data[s])
        seconds = time.perf_counter() - t
        return {
            "shards_retrained": touched,
            "seconds": seconds,
            "fingerprint_before": before,
            "fingerprint_after": {s: self.shards[s].fingerprint() for s in touched},
            "still_contains": [r for r in rids if self.contains(r)],
        }
