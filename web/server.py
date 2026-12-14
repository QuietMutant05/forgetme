"""ForgetMe web app: a macOS-style privacy control center.

Run locally:   uvicorn web.server:app --port 7860      (from the repo root)
Hugging Face:  the Dockerfile in the repo root starts this on port 7860.

Each visitor gets a private, in-memory copy of a small AI shopping assistant with
30 simulated sellers. Nothing is written to disk. A visitor's copy is wiped when
they press "End session", after 30 minutes without activity, or on restart.
"""
from __future__ import annotations

import json
import secrets
import sys
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from forgetme import pii  # noqa: E402
from forgetme.demo import ME, build_world, sample_files  # noqa: E402
from forgetme.policy import DAY, PURPOSES, PurposeViolation  # noqa: E402
from forgetme.report import usage_report  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "forgetme_session"
TTL_SECONDS = 30 * 60
MAX_SESSIONS = 60
MAX_FILES, MAX_FILE_BYTES, MAX_TOTAL_BYTES = 10, 50_000, 200_000
SHORT = {"answer_questions": "Search", "improve_model": "Model training", "analytics": "Usage statistics"}
STORE = {"raw_files": "storage", "search_index": "the search index", "model": "the AI model"}


class Session:
    def __init__(self) -> None:
        self.world = build_world()
        self.lock = threading.Lock()
        self.seen = time.time()


SESSIONS: dict[str, Session] = {}
_sessions_lock = threading.Lock()
app = FastAPI(title="ForgetMe", docs_url="/api/docs", redoc_url=None)


def _sweep() -> None:
    cutoff = time.time() - TTL_SECONDS
    for sid in [s for s, v in SESSIONS.items() if v.seen < cutoff]:
        SESSIONS.pop(sid, None)
    while len(SESSIONS) > MAX_SESSIONS:
        SESSIONS.pop(min(SESSIONS, key=lambda s: SESSIONS[s].seen), None)


def session(request: Request, response: Response, fresh: bool = False) -> Session:
    sid = request.cookies.get(COOKIE)
    with _sessions_lock:
        _sweep()
        s = None if fresh or not sid else SESSIONS.get(sid)
        if s is None:
            if sid and fresh:
                SESSIONS.pop(sid, None)
            sid = secrets.token_urlsafe(24)
            s = SESSIONS[sid] = Session()
            response.set_cookie(COOKIE, sid, httponly=True, samesite="lax", max_age=TTL_SECONDS * 4)
        s.seen = time.time()
        return s


# ------------------------------------------------------------------ dashboard
def _sentence(e: dict) -> tuple[str, str]:
    """Plain-language line and a tone (ok, bad, info, del) for one ledger event."""
    t, p, n, m = e["event"], e["purpose"], e["records"], e["detail"] or {}
    what = SHORT.get(p, p or "")
    files = f"{n} file{'s' if n != 1 else ''}"
    if t == "UPLOAD":
        found = m.get("personal_data_found") or {}
        extra = f", personal info spotted: {sum(found.values())}" if found else ""
        return f"You uploaded {files}{extra}", "info"
    if t == "CONSENT_GRANT":
        return f"You allowed {what} for {m.get('days', '?'):g} days", "ok"
    if t == "CONSENT_REVOKE":
        return f"You turned off {what}", "info"
    if t == "ACCESS":
        job = "Nightly training" if p == "improve_model" else "Statistics job" if p == "analytics" else "Search"
        return f"{job} used {files} for {what.lower()}", "ok"
    if t == "ACCESS_DENIED":
        return f"Blocked: {e['job'] or 'a job'} tried to use {files if n else 'your files'} for {what.lower()} without permission", "bad"
    if t == "RETRIEVE":
        return f"Search answered your question from {files}", "ok"
    if t == "TRAIN":
        return f"Model trained on {files} (part {m.get('shard', 0) + 1} of 5)", "ok"
    if t == "EXPIRE":
        return f"Your permission for {what} ran out", "info"
    if t == "DELETE":
        return f"Deleted {files} from {STORE.get(m.get('store'), m.get('store'))}: {m.get('reason', '')}", "del"
    if t == "VERIFY":
        ok = m.get("raw_files_left") == 0 and m.get("index_entries_left") == 0 and m.get("model_records_left") == 0
        return ("Deletion checked: nothing left anywhere" if ok else "Deletion check found leftovers"), ("del" if ok else "bad")
    return t.title(), "info"


def dashboard(world: dict) -> dict:
    app_, now = world["app"], world["now"]
    rep = usage_report(app_, ME, now)
    live = [r for r in app_.records.values() if r.user == ME]
    in_index = {r.rid for r in live if app_.index.holds(r.rid)}
    in_model = {r.rid for r in live if app_.model is not None and app_.model.contains(r.rid)}
    in_use = len(in_index | in_model)
    perms = []
    for key, desc in PURPOSES.items():
        g = app_.consents.get(ME, key)
        on = bool(g and g.active(now))
        u = rep["used_by_purpose"][key]
        perms.append({
            "purpose": key, "name": SHORT[key], "description": desc, "on": on,
            "days_total": None if not g else round((g.expires_at - g.granted_at) / DAY),
            "days_left": round((g.expires_at - now) / DAY, 1) if on else 0,
            "expired": bool(g and g.revoked_at is None and now >= g.expires_at),
            "times_used": u["times"], "last_used_day": None if u["last"] is None else round(u["last"] / DAY, 1),
        })
    cert = world["cert"]
    memory = None
    if app_.model is not None and any(r.label for r in live):
        p = app_.memory_score(ME)
        memory = {"percentile": round(p, 3), "source": "live"}
    elif cert and cert["payload"]["checks"]["memory_percentile_after"] is not None:
        c = cert["payload"]["checks"]
        memory = {"percentile": c["memory_percentile_after"], "before": c["memory_percentile_before"], "source": "certificate"}
    if memory is not None:
        memory["baseline"] = world.get("memory_baseline")
    ok, bad = app_.ledger.verify()
    events = rep["timeline"]
    activity = []
    for e in reversed(events[-80:]):
        text, tone = _sentence(e)
        activity.append({"day": round(e["time"] / DAY, 1), "text": text, "tone": tone, "type": e["event"]})
    flagged = [{"name": r.name, "kinds": r.pii, "preview": pii.redact(r.text)[:240]} for r in live if r.pii]
    return {
        "day": round(now / DAY, 1),
        "started": rep["files_uploaded"] > 0,
        "files": {"uploaded": rep["files_uploaded"], "live": len(live), "in_use": in_use,
                  "kept_idle": len(live) - in_use, "deleted": rep["deleted"].get("raw_files", 0),
                  "in_search": len(in_index), "in_model": len(in_model)},
        "file_list": [{"name": r.name, "search": r.rid in in_index, "model": r.rid in in_model,
                       "personal": bool(r.pii), "labelled": r.label is not None} for r in sorted(live, key=lambda r: r.name)],
        "permissions": perms,
        "blocked": rep["blocked_uses"],
        "held_for_days": rep["held_for_days"],
        "memory": memory,
        "ledger": {"events": len(app_.ledger), "intact": ok, "broken_at": bad, "root": app_.ledger.merkle_root()[:16]},
        "personal": {"counts": rep["personal_data_found"], "files": flagged},
        "activity": activity,
        "certificate": cert,
        "others": len({r.user for r in app_.records.values()} - {ME}),
    }


def _ok(world: dict, message: str = "", **extra) -> dict:
    return {"message": message, "state": dashboard(world), **extra}


# ------------------------------------------------------------------ endpoints
@app.get("/api/state")
def get_state(request: Request, response: Response) -> dict:
    s = session(request, response)
    with s.lock:
        return dashboard(s.world)


@app.post("/api/samples")
def load_samples(request: Request, response: Response) -> dict:
    s = session(request, response)
    with s.lock:
        w = s.world
        if w["loaded_samples"]:
            return _ok(w, "Sample files are already loaded.")
        w["app"].upload(ME, sample_files(w), now=w["now"])
        w["loaded_samples"] = True
        # The model hasn't seen these files yet: this is what "never seen" looks like for them.
        w["memory_baseline"] = w["app"].memory_score(ME)
        return _ok(w, "Loaded 14 product listings and 1 delivery note with personal details.")


@app.post("/api/upload")
async def upload(request: Request, response: Response, files: list[UploadFile] = File(default=[]),
                 text: str = Form(default="")) -> dict:
    s = session(request, response)
    items, total = [], 0
    if len(files) > MAX_FILES:
        raise HTTPException(400, f"Up to {MAX_FILES} files at a time.")
    for f in files:
        raw = await f.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise HTTPException(400, f"{f.filename} is over {MAX_FILE_BYTES // 1000} KB. Text files only, please.")
        if raw.count(b"\x00") > 0:
            raise HTTPException(400, f"{f.filename} doesn't look like a text file.")
        total += len(raw)
        items.append((Path(f.filename or "file.txt").name[:80], raw.decode("utf-8", errors="ignore"), None))
    if text.strip():
        if len(text) > MAX_FILE_BYTES:
            raise HTTPException(400, "That note is too long.")
        total += len(text)
        items.append((f"note_{secrets.token_hex(2)}.txt", text.strip(), None))
    if not items:
        raise HTTPException(400, "Pick a text file or paste some text first.")
    if total > MAX_TOTAL_BYTES:
        raise HTTPException(400, "That's too much text for the demo.")
    with s.lock:
        w = s.world
        w["app"].upload(ME, items, now=w["now"])
        found = {}
        for _, t, _ in items:
            for k, v in pii.summarize(t).items():
                found[k] = found.get(k, 0) + v
        msg = f"Uploaded {len(items)} file{'s' if len(items) != 1 else ''}."
        if found:
            msg += " Personal info spotted: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in found.items()) + "."
        return _ok(w, msg)


class PermIn(BaseModel):
    purpose: str
    on: bool
    days: int = Field(14, ge=1, le=365)


@app.post("/api/permission")
def permission(req: PermIn, request: Request, response: Response) -> dict:
    if req.purpose not in PURPOSES:
        raise HTTPException(400, "Unknown permission")
    s = session(request, response)
    with s.lock:
        w = s.world
        a = w["app"]
        if req.on:
            a.grant(ME, req.purpose, w["now"], req.days)
            if req.purpose == "answer_questions":
                a._index_user(ME, w["now"])
            msg = f"{SHORT[req.purpose]} allowed for {req.days} days."
        else:
            a.revoke(ME, req.purpose, w["now"])
            msg = f"{SHORT[req.purpose]} turned off. Your files were removed from it."
        return _ok(w, msg)


class AskIn(BaseModel):
    q: str = Field(..., min_length=1, max_length=300)


@app.post("/api/ask")
def ask(req: AskIn, request: Request, response: Response) -> dict:
    s = session(request, response)
    with s.lock:
        w = s.world
        try:
            hits = w["app"].ask(ME, req.q, now=w["now"])
        except PurposeViolation:
            w["app"].ledger.append("ACCESS_DENIED", ME, w["now"], purpose="answer_questions", job="search")
            return _ok(w, "Blocked: you haven't allowed Search. Turn it on in Permissions.", hits=[], blocked=True)
        return _ok(w, f"{len(hits)} result{'s' if len(hits) != 1 else ''} from your files.", blocked=False,
                   hits=[{"name": h.name, "snippet": pii.redact(h.text)[:220]} for h in hits])


def _run_jobs(w: dict) -> dict:
    a = w["app"]
    out = a.train(now=w["now"], job=f"nightly-train-{w['train_runs']}")
    w["train_runs"] += 1
    a.analytics(now=w["now"])
    return out


@app.post("/api/jobs")
def run_jobs(request: Request, response: Response) -> dict:
    s = session(request, response)
    with s.lock:
        w = s.world
        out = _run_jobs(w)
        mine = w["app"].consents.allowed(ME, "improve_model", w["now"])
        return _ok(w, f"Trained the shared model on {out['examples']} files from {out['users']} sellers. "
                      + ("Your listings were included." if mine else "Your files were skipped."))


class TimeIn(BaseModel):
    days: int = Field(..., ge=1, le=120)


@app.post("/api/time")
def time_travel(req: TimeIn, request: Request, response: Response) -> dict:
    s = session(request, response)
    with s.lock:
        w = s.world
        before = len(w["app"].ledger.events(user=ME))
        w["now"] += req.days * DAY
        affected = w["app"].enforce_retention(w["now"])
        _run_jobs(w)
        new = w["app"].ledger.events(user=ME)[before:]
        expired = [SHORT[e.purpose] for e in new if e.type == "EXPIRE"]
        msg = f"Jumped {req.days} days to day {w['now'] / DAY:.0f}. Nightly jobs ran."
        if expired:
            msg += " Expired: " + ", ".join(expired) + "."
        if ME in affected and not any(r.user == ME for r in w["app"].records.values()):
            msg += " No permission was left, so your files were deleted."
        return _ok(w, msg)


@app.post("/api/forget")
def forget(request: Request, response: Response) -> dict:
    s = session(request, response)
    with s.lock:
        w = s.world
        if not any(r.user == ME for r in w["app"].records.values()):
            raise HTTPException(400, "There's nothing of yours to delete.")
        w["cert"] = w["app"].forget(ME, now=w["now"])
        return _ok(w, "Deleted from storage, search and the AI model, and checked.")


@app.get("/api/certificate")
def certificate(request: Request, response: Response):
    s = session(request, response)
    if not s.world["cert"]:
        raise HTTPException(404, "No certificate yet")
    return JSONResponse(s.world["cert"], headers={"content-disposition": "attachment; filename=forgetme-certificate.json"})


class CertIn(BaseModel):
    cert: dict


@app.post("/api/certificate/verify")
def verify(req: CertIn, request: Request, response: Response) -> dict:
    s = session(request, response)
    try:
        ok = s.world["app"].verify_certificate(req.cert)
    except Exception:
        ok = False
    return {"valid": bool(ok)}


@app.post("/api/ledger/tamper")
def tamper(request: Request, response: Response) -> dict:
    s = session(request, response)
    with s.lock:
        w = s.world
        lg = w["app"].ledger
        evs = [e for e in lg.events(user=ME) if e.type in ("ACCESS", "TRAIN")] or lg.events()
        target = evs[0]
        body = target.body()
        body["purpose"] = "analytics" if body["purpose"] != "analytics" else "improve_model"
        lg.db.execute("UPDATE events SET body=? WHERE seq=?",
                      (json.dumps(body, sort_keys=True, separators=(",", ":")), target.seq))
        return _ok(w, f"An insider quietly rewrote event {target.seq} to hide what your data was used for.")


@app.post("/api/reset")
def reset(request: Request, response: Response) -> dict:
    s = session(request, response, fresh=True)
    with s.lock:
        return _ok(s.world, "Started fresh.")


@app.delete("/api/session")
def end_session(request: Request, response: Response) -> dict:
    sid = request.cookies.get(COOKIE)
    with _sessions_lock:
        gone = SESSIONS.pop(sid, None) is not None if sid else False
    response.delete_cookie(COOKIE)
    return {"wiped": gone}


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "sessions": len(SESSIONS)}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")
