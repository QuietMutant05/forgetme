"""ForgetMe core: an AI app whose every use of user data is consented, logged,
time-limited and deletable, with a signed proof of deletion.

The "AI app" has three things that use user files:
  - a search index that answers each user's questions from their own files
  - a shared classifier trained on files from users who allow it (SISA shards)
  - anonymous analytics
Every read goes through `_use`, which checks consent and writes the ledger.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field

import numpy as np

from . import pii
from .audit import membership_scores, percentile_vs_reference, sign, verify_signature
from .index import BM25Index
from .ledger import Ledger, sha256
from .policy import DAY, PURPOSES, ConsentRegistry, PurposeViolation
from .unlearn import Example, SISAModel, shard_of


@dataclass
class Record:
    rid: str
    user: str
    name: str
    text: str
    label: str | None
    uploaded_at: float
    pii: dict = field(default_factory=dict)


class ForgetMeApp:
    def __init__(self, classes: list[str], n_shards: int = 5, reference: list[Example] | None = None,
                 secret: bytes | None = None, ledger_path: str = ":memory:", strangers: list[Example] | None = None):
        self.ledger = Ledger(ledger_path)
        self.consents = ConsentRegistry()
        self.records: dict[str, Record] = {}
        self.index = BM25Index()
        self.classes = classes
        self.n_shards = n_shards
        self.model: SISAModel | None = None
        self.secret = secret or secrets.token_bytes(32)
        self._seq = 0
        # Public reference data (never user data) to calibrate "does the model remember you?"
        self.reference_examples = reference or []
        self.reference_model = SISAModel(classes, 1).fit(reference) if reference else None
        # Public records that no model here was trained on: what "never seen" looks like.
        self.stranger_examples = strangers or []
        self._stranger_scores: np.ndarray | None = None

    # ---- consent -------------------------------------------------------
    def grant(self, user: str, purpose: str, now: float, days: float) -> None:
        self.consents.grant(user, purpose, now, days)
        self.ledger.append("CONSENT_GRANT", user, now, purpose=purpose, meta={"days": days})

    def revoke(self, user: str, purpose: str, now: float) -> None:
        if self.consents.revoke(user, purpose, now):
            self.ledger.append("CONSENT_REVOKE", user, now, purpose=purpose)
            self._stop_purpose(user, purpose, now, reason="consent revoked")

    # ---- upload --------------------------------------------------------
    def upload(self, user: str, files: list[tuple[str, str, str | None]], now: float) -> list[str]:
        """files: (name, text, label or None). Returns record ids."""
        rids, found = [], {}
        for name, text, label in files:
            self._seq += 1
            rid = f"r{self._seq:06d}"
            hits = pii.summarize(text)
            for k, v in hits.items():
                found[k] = found.get(k, 0) + v
            self.records[rid] = Record(rid, user, name, text, label, now, hits)
            rids.append(rid)
        self.ledger.append("UPLOAD", user, now, rids, meta={"files": len(rids), "personal_data_found": found})
        if self.consents.allowed(user, "answer_questions", now):
            self._index_user(user, now)
        return rids

    def _owned(self, user: str) -> list[Record]:
        return [r for r in self.records.values() if r.user == user]

    def _use(self, user: str, rids: list[str], purpose: str, job: str, now: float) -> bool:
        if not self.consents.allowed(user, purpose, now):
            self.ledger.append("ACCESS_DENIED", user, now, rids, purpose=purpose, job=job)
            return False
        self.ledger.append("ACCESS", user, now, rids, purpose=purpose, job=job)
        return True

    # ---- the three uses --------------------------------------------------
    def _index_user(self, user: str, now: float) -> None:
        new = [r for r in self._owned(user) if not self.index.holds(r.rid)]
        if new and self._use(user, [r.rid for r in new], "answer_questions", "index", now):
            for r in new:
                self.index.add(r.rid, user, r.text)

    def ask(self, user: str, question: str, now: float, k: int = 3) -> list[Record]:
        if not self.consents.allowed(user, "answer_questions", now):
            raise PurposeViolation("this user has not allowed their files to be searched")
        self._index_user(user, now)
        hits = [self.records[rid] for rid, _ in self.index.search(question, owner=user, k=k)]
        self.ledger.append("RETRIEVE", user, now, [h.rid for h in hits], purpose="answer_questions",
                           job="ask", meta={"question_sha": sha256(question)[:12], "results": len(hits)})
        return hits

    def train(self, now: float, job: str = "train") -> dict:
        """Train the shared model on files of every user who allows it right now."""
        by_user: dict[str, list[Record]] = {}
        for r in self.records.values():
            if r.label is not None:
                by_user.setdefault(r.user, []).append(r)
        examples = []
        for user, recs in by_user.items():
            if self._use(user, [r.rid for r in recs], "improve_model", job, now):
                examples += [Example(r.rid, r.user, r.text, r.label) for r in recs]
        self.model = SISAModel(self.classes, self.n_shards).fit(examples)
        for user in sorted({e.user for e in examples}):
            rids = [e.rid for e in examples if e.user == user]
            self.ledger.append("TRAIN", user, now, rids, purpose="improve_model", job=job,
                               meta={"shard": shard_of(user, self.n_shards)})
        self._stranger_scores = None
        return {"examples": len(examples), "users": len({e.user for e in examples})}

    def analytics(self, now: float) -> dict[str, int]:
        counts: dict[str, int] = {}
        for user in {r.user for r in self.records.values()}:
            recs = [r for r in self._owned(user) if r.label]
            if recs and self._use(user, [r.rid for r in recs], "analytics", "stats", now):
                for r in recs:
                    counts[r.label] = counts.get(r.label, 0) + 1
        return counts

    def predict(self, text: str) -> str | None:
        return self.model.predict([text])[0] if self.model else None

    # ---- memory check ------------------------------------------------------
    def memory_score(self, user: str, examples: list[Example] | None = None, draws: int = 2000) -> float | None:
        """How strongly the model remembers this user's records, as a percentile among strangers.

        The user's score is the mean calibrated margin over their n records. It is compared with the means of
        random groups of n records the model never saw (public strangers), so 0.5 means "looks like a stranger"
        and values near 1.0 mean the model clearly remembers them.
        """
        if self.model is None or self.reference_model is None or not self.stranger_examples:
            return None
        ex = examples or [Example(r.rid, r.user, r.text, r.label) for r in self._owned(user) if r.label]
        if not ex:
            return None
        if self._stranger_scores is None:
            self._stranger_scores = membership_scores(self.model, self.stranger_examples, self.reference_model)
        n = min(len(ex), len(self._stranger_scores))
        rng = np.random.default_rng(0)
        groups = rng.choice(self._stranger_scores, size=(draws, n), replace=True).mean(axis=1)
        s = float(np.mean(membership_scores(self.model, ex, self.reference_model)))
        return percentile_vs_reference(s, groups)

    # ---- deletion ------------------------------------------------------
    def _stop_purpose(self, user: str, purpose: str, now: float, reason: str) -> dict:
        rids = {r.rid for r in self._owned(user)}
        out = {}
        if purpose == "answer_questions":
            removed = [rid for rid in rids if self.index.remove(rid)]
            if removed:
                self.ledger.append("DELETE", user, now, removed, purpose=purpose, meta={"store": "search_index", "reason": reason})
            out["search_index"] = len(removed)
        if purpose == "improve_model" and self.model is not None:
            held = {rid for rid in rids if self.model.contains(rid)}
            if held:
                info = self.model.forget(held)
                self.ledger.append("DELETE", user, now, held, purpose=purpose,
                                   meta={"store": "model", "shards_retrained": info["shards_retrained"], "reason": reason})
                self._stranger_scores = None
                out["model"] = info
        return out

    def enforce_retention(self, now: float) -> list[str]:
        """Expired consent means the data leaves that use. No consent left means the file itself is deleted."""
        affected = []
        for user in sorted({r.user for r in self.records.values()}):
            for purpose, g in self.consents.grants(user).items():
                if g.revoked_at is None and now >= g.expires_at and not g.__dict__.get("_expired_logged"):
                    g.__dict__["_expired_logged"] = True
                    self.ledger.append("EXPIRE", user, now, purpose=purpose)
                    self._stop_purpose(user, purpose, now, reason="retention period ended")
                    affected.append(user)
            if not any(self.consents.allowed(user, p, now) for p in PURPOSES):
                gone = [r.rid for r in self._owned(user)]
                if gone and self.consents.grants(user):
                    for rid in gone:
                        del self.records[rid]
                    self.ledger.append("DELETE", user, now, gone, meta={"store": "raw_files", "reason": "no active consent"})
        return sorted(set(affected))

    def forget(self, user: str, now: float) -> dict:
        """Delete everything about a user, check it, and return a signed certificate."""
        recs = self._owned(user)
        rids = {r.rid for r in recs}
        examples = [Example(r.rid, r.user, r.text, r.label) for r in recs if r.label]
        memory_before = self.memory_score(user, examples) if examples else None

        idx = self._stop_purpose(user, "answer_questions", now, reason="user asked to be forgotten")
        mdl = self._stop_purpose(user, "improve_model", now, reason="user asked to be forgotten")
        for rid in rids:
            del self.records[rid]
        self.ledger.append("DELETE", user, now, rids, meta={"store": "raw_files", "reason": "user asked to be forgotten"})
        for p in PURPOSES:
            self.consents.revoke(user, p, now)

        # independent checks
        probe_hits = []
        for r in recs:
            for hit, _ in self.index.search(r.text, owner=None, k=5):
                if hit in rids:
                    probe_hits.append(hit)
        memory_after = self.memory_score(user, examples) if examples else None
        ok, bad = self.ledger.verify()
        checks = {
            "raw_files_left": sum(1 for r in self.records.values() if r.rid in rids),
            "index_entries_left": sum(1 for rid in rids if self.index.holds(rid)),
            "search_probe_hits": len(probe_hits),
            "model_records_left": sum(1 for rid in rids if self.model and self.model.contains(rid)),
            "memory_percentile_before": None if memory_before is None else round(memory_before, 3),
            "memory_percentile_after": None if memory_after is None else round(memory_after, 3),
            "ledger_intact": ok,
        }
        self.ledger.append("VERIFY", user, now, rids, meta={k: v for k, v in checks.items() if k != "ledger_intact"} | {"ledger_intact": ok})
        payload = {
            "user": sha256(user)[:16],
            "issued_at": now,
            "records_deleted": len(rids),
            "stores_purged": ["raw_files", "search_index"] + (["model"] if mdl.get("model") else []),
            "model_shards_retrained": (mdl.get("model") or {}).get("shards_retrained", []),
            "shard_fingerprints": (mdl.get("model") or {}).get("fingerprint_after", {}),
            "checks": checks,
            "ledger_root": self.ledger.merkle_root(),
            "ledger_events": len(self.ledger),
        }
        return sign(payload, self.secret)

    def verify_certificate(self, cert: dict) -> bool:
        return verify_signature(cert, self.secret)
