"""Purpose-bound consent with expiry.

A user grants each purpose separately, for a limited time. Every read of user
data goes through `ConsentRegistry.allowed`, so data given for "answer my
questions" can't quietly be used to train a shared model.
"""
from __future__ import annotations

from dataclasses import dataclass

DAY = 86_400.0

PURPOSES = {
    "answer_questions": "Search my files to answer my own questions",
    "improve_model": "Use my files to train the shared AI model",
    "analytics": "Count my usage in anonymous statistics",
}


class PurposeViolation(PermissionError):
    pass


@dataclass
class Grant:
    purpose: str
    granted_at: float
    expires_at: float
    revoked_at: float | None = None

    def active(self, now: float) -> bool:
        return self.revoked_at is None and self.granted_at <= now < self.expires_at


class ConsentRegistry:
    def __init__(self):
        self._grants: dict[tuple[str, str], Grant] = {}

    def grant(self, user: str, purpose: str, now: float, days: float) -> Grant:
        if purpose not in PURPOSES:
            raise ValueError(f"unknown purpose {purpose}")
        g = Grant(purpose, now, now + days * DAY)
        self._grants[(user, purpose)] = g
        return g

    def revoke(self, user: str, purpose: str, now: float) -> bool:
        g = self._grants.get((user, purpose))
        if g and g.revoked_at is None:
            g.revoked_at = now
            return True
        return False

    def allowed(self, user: str, purpose: str, now: float) -> bool:
        g = self._grants.get((user, purpose))
        return bool(g and g.active(now))

    def get(self, user: str, purpose: str) -> Grant | None:
        return self._grants.get((user, purpose))

    def grants(self, user: str) -> dict[str, Grant]:
        return {p: g for (u, p), g in self._grants.items() if u == user}
