"""Check that a deletion really worked, and sign the result.

Three independent checks:

1. Membership inference. An attacker who has your files asks "was this model
   trained on them?". The score is the model's margin on your records,
   optionally calibrated against a reference model trained only on other
   people's data (so naturally easy records don't look like members). If the
   model still separates your records from never-seen ones, it remembers you.
2. Retrieval probe. Search the index with the exact text of every deleted
   record; none of them may come back.
3. Ledger integrity. The hash chain must verify end to end.

The certificate is a JSON summary signed with HMAC-SHA256, so the app (or an
auditor holding the key) can later prove it wasn't edited.
"""
from __future__ import annotations

import hashlib
import hmac
import json

import numpy as np
from sklearn.metrics import roc_auc_score

from .unlearn import Example, SISAModel


def membership_scores(model: SISAModel, examples: list[Example],
                      reference: SISAModel | None = None) -> np.ndarray:
    texts, labels = [e.text for e in examples], [e.label for e in examples]
    s = model.margins(texts, labels)
    if reference is not None:
        s = s - reference.margins(texts, labels)
    return s


def per_user(examples: list[Example], scores: np.ndarray) -> dict[str, float]:
    acc: dict[str, list[float]] = {}
    for e, v in zip(examples, scores):
        acc.setdefault(e.user, []).append(float(v))
    return {u: float(np.mean(v)) for u, v in acc.items()}


def auc(pos: list[float] | np.ndarray, neg: list[float] | np.ndarray) -> float:
    """AUC of telling `pos` (claimed members) from `neg` (true non-members). 0.5 = can't tell."""
    pos, neg = np.asarray(pos), np.asarray(neg)
    y = np.r_[np.ones(len(pos)), np.zeros(len(neg))]
    return float(roc_auc_score(y, np.r_[pos, neg]))


def percentile_vs_reference(score: float, reference_scores: list[float] | np.ndarray) -> float:
    """Share of known non-members whose score is below this user's (0.5 = looks like a stranger)."""
    return float(np.mean(np.asarray(reference_scores) < score))


def sign(payload: dict, key: bytes) -> dict:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return {"payload": payload, "signature": hmac.new(key, body.encode(), hashlib.sha256).hexdigest()}


def verify_signature(cert: dict, key: bytes) -> bool:
    body = json.dumps(cert["payload"], sort_keys=True, separators=(",", ":"))
    good = hmac.new(key, body.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(good, cert["signature"])
