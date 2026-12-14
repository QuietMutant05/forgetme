import pytest

from forgetme.app import ForgetMeApp
from forgetme.policy import DAY, PurposeViolation
from forgetme.report import usage_report
from forgetme.unlearn import Example, SISAModel

TOPICS = {
    "bed": "wooden bed frame queen size headboard slats mattress support bedroom",
    "rug": "area rug wool woven living room floor carpet pile soft",
    "lamp": "table lamp light bulb shade brass desk lighting bedside",
}


def docs(label, n, tag):
    return [(f"{label}{i}.txt", f"{TOPICS[label]} {tag} item {i} variant {i * 7}", label) for i in range(n)]


def make_app():
    ref = [Example(f"ref{l}{i}", f"refuser{i}", f"{TOPICS[l]} reference {i}", l) for l in TOPICS for i in range(6)]
    return ForgetMeApp(sorted(TOPICS), n_shards=3, reference=ref, secret=b"k" * 32)


def test_purpose_binding_blocks_and_logs():
    app = make_app()
    app.upload("asha", docs("bed", 3, "asha"), now=0)
    with pytest.raises(PurposeViolation):
        app.ask("asha", "bed frame", now=1)
    app.grant("asha", "answer_questions", now=1, days=30)
    hits = app.ask("asha", "wooden bed headboard", now=2)
    assert hits and all(h.user == "asha" for h in hits)
    # no permission to train: the training job must skip her files and log the blocked use
    app.upload("ben", docs("rug", 4, "ben") + docs("lamp", 4, "ben"), now=0)
    app.grant("ben", "improve_model", now=0, days=30)
    out = app.train(now=3)
    assert out["users"] == 1
    assert any(e.type == "ACCESS_DENIED" for e in app.ledger.events(user="asha"))


def test_search_is_private_to_owner():
    app = make_app()
    for u, lab in [("asha", "bed"), ("ben", "rug")]:
        app.grant(u, "answer_questions", 0, 30)
        app.upload(u, docs(lab, 3, u), now=0)
    hits = app.ask("ben", "wooden bed frame headboard", now=1)
    assert all(h.user == "ben" for h in hits)


def test_forget_removes_everything_and_signs_certificate():
    app = make_app()
    users = {"asha": "bed", "ben": "rug", "chen": "lamp", "dev": "bed", "esha": "rug", "farid": "lamp"}
    for u, lab in users.items():
        app.upload(u, docs(lab, 4, u), now=0)
        for p in ["answer_questions", "improve_model"]:
            app.grant(u, p, now=0, days=30)
    app.ask("asha", "bed frame", now=1)
    app.train(now=2)
    cert = app.forget("asha", now=3)
    c = cert["payload"]["checks"]
    assert c["raw_files_left"] == 0 and c["index_entries_left"] == 0
    assert c["search_probe_hits"] == 0 and c["model_records_left"] == 0
    assert c["ledger_intact"] is True
    assert "model" in cert["payload"]["stores_purged"]
    assert app.verify_certificate(cert)
    cert["payload"]["records_deleted"] = 0
    assert not app.verify_certificate(cert)
    rep = usage_report(app, "asha", now=4)
    assert rep["still_held"] == {"raw_files": 0, "search_index": 0, "model": 0}
    assert rep["deleted"]["raw_files"] == 4
    # other users are untouched
    assert usage_report(app, "ben", now=4)["still_held"]["model"] == 4


def test_retention_expiry_unlearns_then_deletes():
    app = make_app()
    for u, lab in [("asha", "bed"), ("ben", "rug"), ("chen", "lamp")]:
        app.upload(u, docs(lab, 3, u), now=0)
        app.grant(u, "improve_model", now=0, days=7 if u == "asha" else 90)
    app.train(now=1)
    assert any(app.model.contains(r.rid) for r in app.records.values() if r.user == "asha")
    app.enforce_retention(now=8 * DAY)
    assert not any(r.user == "asha" for r in app.records.values())
    rep = usage_report(app, "asha", now=8 * DAY)
    assert rep["deleted"]["model"] == 3 and rep["deleted"]["raw_files"] == 3
    assert rep["held_for_days"] == 8.0


def test_sisa_forget_equals_retrain_from_scratch():
    ex = [Example(f"r{l}{i}", f"u{i % 9}", f"{TOPICS[l]} {i} {i * 3}", l) for l in TOPICS for i in range(18)]
    m = SISAModel(sorted(TOPICS), n_shards=3).fit(ex)
    gone = {e.rid for e in ex if e.user == "u4"}
    info = m.forget(gone)
    assert len(info["shards_retrained"]) == 1 and not info["still_contains"]
    fresh = SISAModel(sorted(TOPICS), n_shards=3).fit([e for e in ex if e.rid not in gone])
    assert [s.fingerprint() for s in m.shards] == [s.fingerprint() for s in fresh.shards]
