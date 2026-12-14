"""Append-only, hash-chained event ledger with Merkle proofs.

The ledger never stores file contents. It stores salted hashes of record ids,
counts, purposes and timestamps, so it can outlive the data it describes
without leaking it.

Each event's hash covers the previous event's hash, so editing or deleting any
past event breaks the chain from that point on (`verify`). A Merkle tree over
the event hashes gives a single root that can be published, and a short proof
that one event is part of that history (`proof` / `verify_proof`).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from typing import Iterable

GENESIS = "0" * 64
EVENT_TYPES = {
    "UPLOAD", "CONSENT_GRANT", "CONSENT_REVOKE", "ACCESS", "ACCESS_DENIED",
    "TRAIN", "RETRIEVE", "DELETE", "EXPIRE", "VERIFY",
}


def sha256(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()


def _canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@dataclass
class Event:
    seq: int
    ts: float
    type: str
    user: str
    purpose: str | None
    job: str | None
    record_hashes: list[str]
    meta: dict
    prev_hash: str
    hash: str

    def body(self) -> dict:
        return {
            "seq": self.seq, "ts": self.ts, "type": self.type, "user": self.user,
            "purpose": self.purpose, "job": self.job,
            "record_hashes": self.record_hashes, "meta": self.meta,
            "prev_hash": self.prev_hash,
        }


class Ledger:
    """SQLite-backed append-only ledger.

    `salt` keeps record-id hashes from being reversed by guessing ids.
    """

    def __init__(self, path: str = ":memory:", salt: str = "forgetme"):
        self.salt = salt
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, body TEXT NOT NULL, hash TEXT NOT NULL)"
        )
        self.db.commit()

    # ---- writing -------------------------------------------------------
    def record_hash(self, record_id: str) -> str:
        return sha256(f"{self.salt}:{record_id}")[:16]

    def _last(self) -> tuple[int, str]:
        row = self.db.execute("SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        return (row[0], row[1]) if row else (-1, GENESIS)

    def append(self, type: str, user: str, ts: float, record_ids: Iterable[str] = (),
               purpose: str | None = None, job: str | None = None, meta: dict | None = None) -> Event:
        if type not in EVENT_TYPES:
            raise ValueError(f"unknown event type {type}")
        last_seq, prev = self._last()
        ev = Event(
            seq=last_seq + 1, ts=float(ts), type=type, user=user, purpose=purpose, job=job,
            record_hashes=sorted(self.record_hash(r) for r in record_ids), meta=meta or {},
            prev_hash=prev, hash="",
        )
        ev.hash = sha256(_canonical(ev.body()))
        self.db.execute("INSERT INTO events VALUES (?, ?, ?)", (ev.seq, _canonical(ev.body()), ev.hash))
        self.db.commit()
        return ev

    # ---- reading -------------------------------------------------------
    def events(self, user: str | None = None, type: str | None = None) -> list[Event]:
        out = []
        for _, body, h in self.db.execute("SELECT seq, body, hash FROM events ORDER BY seq"):
            b = json.loads(body)
            if user is not None and b["user"] != user:
                continue
            if type is not None and b["type"] != type:
                continue
            out.append(Event(hash=h, **b))
        return out

    def __len__(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    # ---- integrity -----------------------------------------------------
    def verify(self) -> tuple[bool, int | None]:
        """Recompute the chain. Returns (ok, seq of the first bad event)."""
        prev = GENESIS
        expected_seq = 0
        for seq, body, h in self.db.execute("SELECT seq, body, hash FROM events ORDER BY seq"):
            b = json.loads(body)
            if seq != expected_seq or b["seq"] != seq or b["prev_hash"] != prev or sha256(_canonical(b)) != h:
                return False, seq
            prev = h
            expected_seq += 1
        return True, None

    def leaf_hashes(self) -> list[str]:
        return [h for (h,) in self.db.execute("SELECT hash FROM events ORDER BY seq")]

    def merkle_root(self) -> str:
        return merkle_root(self.leaf_hashes())

    def proof(self, seq: int) -> list[tuple[str, str]]:
        return merkle_proof(self.leaf_hashes(), seq)


# ---- Merkle helpers (pure functions, also used by certificates) -----------
def _pair(a: str, b: str) -> str:
    return sha256(a + b)


def merkle_root(leaves: list[str]) -> str:
    if not leaves:
        return GENESIS
    level = list(leaves)
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [_pair(level[i], level[i + 1]) for i in range(0, len(level), 2)]
    return level[0]


def merkle_proof(leaves: list[str], index: int) -> list[tuple[str, str]]:
    """Sibling hashes from leaf to root, each tagged 'L' or 'R' (side of the sibling)."""
    if not 0 <= index < len(leaves):
        raise IndexError(index)
    proof, level, i = [], list(leaves), index
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        sib = i ^ 1
        proof.append(("L" if sib < i else "R", level[sib]))
        level = [_pair(level[j], level[j + 1]) for j in range(0, len(level), 2)]
        i //= 2
    return proof


def verify_proof(leaf: str, proof: list[tuple[str, str]], root: str) -> bool:
    h = leaf
    for side, sib in proof:
        h = _pair(sib, h) if side == "L" else _pair(h, sib)
    return h == root
