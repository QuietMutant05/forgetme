"""Find personal data in uploaded text before an AI app touches it.

Rule-based on purpose: each detector is a pattern plus a checksum or context
check where one exists (Luhn for cards, Verhoeff for Aadhaar), so the scanner
is fast, explainable and has no false positives from random 12-digit numbers
that fail the checksum. The ledger stores only the categories and counts it
finds, never the values.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def verhoeff_valid(num: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(num)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


def luhn_valid(num: str) -> bool:
    digits = [int(d) for d in num][::-1]
    total = 0
    for i, d in enumerate(digits):
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


@dataclass(frozen=True)
class Finding:
    kind: str
    start: int
    end: int
    value: str


_PATTERNS = {
    "email": re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"),
    "upi_id": re.compile(r"\b[\w.-]{2,}@(?:ok\w+|ybl|paytm|upi|apl|ibl|axl|icici|sbi|hdfcbank)\b", re.I),
    "phone_in": re.compile(r"(?<![\w+])(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)"),
    "pan": re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
    "aadhaar": re.compile(r"(?<!\d)[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}(?!\d)"),
    "card": re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)"),
    "ipv4": re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"),
}


def scan(text: str) -> list[Finding]:
    found: list[Finding] = []
    taken: list[tuple[int, int]] = []

    def free(s, e):
        return all(e <= a or s >= b for a, b in taken)

    # order matters: more specific detectors claim their spans first
    for kind in ["upi_id", "email", "pan", "aadhaar", "card", "phone_in", "ipv4"]:
        for m in _PATTERNS[kind].finditer(text):
            s, e, v = m.start(), m.end(), m.group(0)
            digits = re.sub(r"\D", "", v)
            if kind == "aadhaar" and not verhoeff_valid(digits):
                continue
            if kind == "card" and not (13 <= len(digits) <= 19 and luhn_valid(digits)):
                continue
            if free(s, e):
                found.append(Finding(kind, s, e, v))
                taken.append((s, e))
    return sorted(found, key=lambda f: f.start)


def summarize(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in scan(text):
        out[f.kind] = out.get(f.kind, 0) + 1
    return out


def redact(text: str) -> str:
    parts, last = [], 0
    for f in scan(text):
        parts.append(text[last:f.start])
        parts.append(f"[{f.kind.upper()}]")
        last = f.end
    parts.append(text[last:])
    return "".join(parts)
