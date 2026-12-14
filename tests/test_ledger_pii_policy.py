import json

import pytest

from forgetme import pii
from forgetme.ledger import Ledger, merkle_proof, merkle_root, verify_proof
from forgetme.policy import DAY, ConsentRegistry


def test_ledger_chain_detects_tampering():
    lg = Ledger()
    for i in range(7):
        lg.append("ACCESS", "u1", ts=i, record_ids=[f"r{i}"], purpose="analytics")
    assert lg.verify() == (True, None)
    # rewrite history: change the purpose of event 3 directly in storage
    body = json.loads(lg.db.execute("SELECT body FROM events WHERE seq=3").fetchone()[0])
    body["purpose"] = "improve_model"
    lg.db.execute("UPDATE events SET body=? WHERE seq=3", (json.dumps(body),))
    assert lg.verify() == (False, 3)


def test_ledger_detects_deleted_event():
    lg = Ledger()
    for i in range(5):
        lg.append("UPLOAD", "u", ts=i, record_ids=[str(i)])
    lg.db.execute("DELETE FROM events WHERE seq=2")
    assert lg.verify() == (False, 3)


def test_ledger_stores_no_raw_ids():
    lg = Ledger(salt="s")
    ev = lg.append("UPLOAD", "u", ts=0, record_ids=["passport_scan.pdf"])
    assert "passport_scan.pdf" not in json.dumps(ev.body())


@pytest.mark.parametrize("n", [1, 2, 5, 8, 13])
def test_merkle_proofs(n):
    leaves = [f"{i:064x}" for i in range(n)]
    root = merkle_root(leaves)
    for i in range(n):
        assert verify_proof(leaves[i], merkle_proof(leaves, i), root)
    assert not verify_proof("f" * 64, merkle_proof(leaves, 0), root)


def test_pii_detectors_with_checksums():
    text = ("mail me at asha.k@example.com or call +91 98765 43210, PAN ABCDE1234F, "
            "aadhaar 2341 2341 2346, card 4111 1111 1111 1111, upi asha@okhdfc, ip 10.0.0.12")
    kinds = pii.summarize(text)
    assert kinds == {"email": 1, "phone_in": 1, "pan": 1, "aadhaar": 1, "card": 1, "upi_id": 1, "ipv4": 1}
    # same shapes that fail the checksums are not flagged
    assert "aadhaar" not in pii.summarize("order no 2341 2341 2345")
    assert "card" not in pii.summarize("ref 4111 1111 1111 1112")
    red = pii.redact(text)
    assert "ABCDE1234F" not in red and "[PAN]" in red and "asha.k@example.com" not in red


def test_consent_expiry_and_revoke():
    c = ConsentRegistry()
    c.grant("u", "improve_model", now=0, days=30)
    assert c.allowed("u", "improve_model", now=29 * DAY)
    assert not c.allowed("u", "improve_model", now=31 * DAY)
    assert not c.allowed("u", "analytics", now=0)
    c.grant("u", "analytics", now=0, days=10)
    c.revoke("u", "analytics", now=1)
    assert not c.allowed("u", "analytics", now=2)
