"""Plain-language usage report for one user, built only from the ledger and
the live stores: what was uploaded, what each purpose used and for how long,
what was deleted, and what is still kept, why and until when."""
from __future__ import annotations

from .policy import DAY, PURPOSES


def usage_report(app, user: str, now: float) -> dict:
    events = app.ledger.events(user=user)
    uploaded = set()
    used: dict[str, set] = {p: set() for p in PURPOSES}
    first_use: dict[str, float] = {}
    last_use: dict[str, float] = {}
    times_used: dict[str, int] = {p: 0 for p in PURPOSES}
    denied = 0
    deleted: dict[str, set] = {}
    timeline = []
    for e in events:
        rh = set(e.record_hashes)
        if e.type == "UPLOAD":
            uploaded |= rh
        elif e.type in ("ACCESS", "RETRIEVE", "TRAIN") and e.purpose:
            if e.type == "ACCESS":
                used[e.purpose] |= rh
                times_used[e.purpose] += 1
            first_use.setdefault(e.purpose, e.ts)
            last_use[e.purpose] = e.ts
        elif e.type == "ACCESS_DENIED":
            denied += 1
        elif e.type == "DELETE":
            deleted.setdefault(e.meta.get("store", "?"), set()).update(rh)
        timeline.append({"time": e.ts, "event": e.type, "purpose": e.purpose, "job": e.job,
                         "records": len(e.record_hashes), "detail": e.meta})

    live = [r for r in app.records.values() if r.user == user]
    in_index = [r for r in live if app.index.holds(r.rid)]
    in_model = [r for r in live if app.model is not None and app.model.contains(r.rid)]
    still_kept = []
    for purpose, desc in PURPOSES.items():
        g = app.consents.get(user, purpose)
        if g and g.active(now):
            still_kept.append({"purpose": purpose, "what": desc,
                               "until": g.expires_at, "days_left": round((g.expires_at - now) / DAY, 1)})
    pii_found: dict[str, int] = {}
    for e in events:
        if e.type == "UPLOAD":
            for k, v in e.meta.get("personal_data_found", {}).items():
                pii_found[k] = pii_found.get(k, 0) + v
    held_since = min((e.ts for e in events if e.type == "UPLOAD"), default=None)
    raw_deleted_at = [e.ts for e in events if e.type == "DELETE" and e.meta.get("store") == "raw_files"]
    held_until = now if live or not raw_deleted_at else max(raw_deleted_at)
    return {
        "files_uploaded": len(uploaded),
        "personal_data_found": pii_found,
        "used_by_purpose": {p: {"files": len(used[p]), "times": times_used[p],
                                "first": first_use.get(p), "last": last_use.get(p)} for p in PURPOSES},
        "blocked_uses": denied,
        "deleted": {store: len(h) for store, h in deleted.items()},
        "still_held": {"raw_files": len(live), "search_index": len(in_index), "model": len(in_model)},
        "held_for_days": None if held_since is None else round((held_until - held_since) / DAY, 1),
        "active_permissions": still_kept,
        "timeline": timeline,
    }
