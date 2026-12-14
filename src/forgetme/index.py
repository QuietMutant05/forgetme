"""A small BM25 inverted index that can truly forget documents.

Search is always scoped to the asking user's own files. Deleting a document
removes its postings and length entry, so the deletion can be checked directly
(`holds`) and by probing with the document's own text.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


class BM25Index:
    def __init__(self, k1: float = 1.2, b: float = 0.75):
        self.k1, self.b = k1, b
        self.postings: dict[str, dict[str, int]] = defaultdict(dict)
        self.length: dict[str, int] = {}
        self.owner: dict[str, str] = {}

    def add(self, rid: str, owner: str, text: str) -> None:
        toks = tokenize(text)
        self.length[rid] = len(toks)
        self.owner[rid] = owner
        for t, c in Counter(toks).items():
            self.postings[t][rid] = c

    def remove(self, rid: str) -> bool:
        if rid not in self.length:
            return False
        for t in list(self.postings):
            self.postings[t].pop(rid, None)
            if not self.postings[t]:
                del self.postings[t]
        del self.length[rid]
        del self.owner[rid]
        return True

    def holds(self, rid: str) -> bool:
        return rid in self.length or any(rid in p for p in self.postings.values())

    def search(self, query: str, owner: str | None = None, k: int = 3) -> list[tuple[str, float]]:
        """BM25 top-k. owner=None searches everything (used only by deletion probes)."""
        n = len(self.length)
        if n == 0:
            return []
        avg = sum(self.length.values()) / n
        scores: dict[str, float] = defaultdict(float)
        for t in set(tokenize(query)):
            post = self.postings.get(t)
            if not post:
                continue
            idf = math.log(1 + (n - len(post) + 0.5) / (len(post) + 0.5))
            for rid, tf in post.items():
                if owner is not None and self.owner[rid] != owner:
                    continue
                dl = self.length[rid]
                scores[rid] += idf * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * dl / avg))
        return sorted(scores.items(), key=lambda x: -x[1])[:k]
