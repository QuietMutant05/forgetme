"""Drives the web app end to end, the way a visitor would."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from web.server import app  # noqa: E402


def test_full_visitor_journey():
    c = TestClient(app)
    s = c.get("/api/state").json()
    assert not s["started"] and s["others"] == 30 and s["ledger"]["intact"]

    assert c.post("/api/ask", json={"q": "bed"}).json()["blocked"]       # no permission yet: blocked and logged
    c.post("/api/samples")
    c.post("/api/permission", json={"purpose": "answer_questions", "on": True, "days": 30})
    c.post("/api/permission", json={"purpose": "improve_model", "on": True, "days": 7})
    r = c.post("/api/ask", json={"q": "wooden bed frame"}).json()
    assert not r["blocked"] and r["hits"]
    s = c.post("/api/jobs").json()["state"]
    assert s["files"]["in_model"] == 14 and s["memory"]["percentile"] > s["memory"]["baseline"]
    assert s["personal"]["counts"]["aadhaar"] == 1 and "[CARD]" in s["personal"]["files"][0]["preview"]

    s = c.post("/api/time", json={"days": 10}).json()["state"]              # training permission runs out
    train = next(p for p in s["permissions"] if p["purpose"] == "improve_model")
    assert train["expired"] and s["files"]["in_model"] == 0
    assert any(a["type"] == "ACCESS_DENIED" for a in s["activity"])

    s = c.post("/api/forget").json()["state"]
    k = s["certificate"]["payload"]["checks"]
    assert k["raw_files_left"] == k["index_entries_left"] == k["model_records_left"] == k["search_probe_hits"] == 0
    cert = c.get("/api/certificate").json()
    assert c.post("/api/certificate/verify", json={"cert": cert}).json()["valid"]
    cert["payload"]["records_deleted"] += 1
    assert not c.post("/api/certificate/verify", json={"cert": cert}).json()["valid"]

    s = c.post("/api/ledger/tamper").json()["state"]
    assert not s["ledger"]["intact"]


def test_forgetting_returns_memory_to_never_seen_level():
    c = TestClient(app)
    c.post("/api/samples")
    for p in ("answer_questions", "improve_model"):
        c.post("/api/permission", json={"purpose": p, "on": True, "days": 30})
    c.post("/api/jobs")
    k = c.post("/api/forget").json()["state"]["certificate"]["payload"]["checks"]
    assert k["memory_percentile_after"] < k["memory_percentile_before"]


def test_uploads_are_private_per_visitor_and_wiped():
    a, b = TestClient(app), TestClient(app)
    r = a.post("/api/upload", data={"text": "call me on 98765 43210"}).json()
    assert r["state"]["personal"]["counts"] == {"phone_in": 1}
    assert b.get("/api/state").json()["files"]["live"] == 0
    assert a.delete("/api/session").json()["wiped"]
    assert a.get("/api/state").json()["files"]["live"] == 0
    assert a.post("/api/upload", files=[("files", ("x.bin", b"\x00\x01", "application/octet-stream"))]).status_code == 400
