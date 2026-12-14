"""Benchmark: does deleting a user's data make the model forget them?

Setup (users are simulated owners of real WANDS product listings):
  - 60% of users: the target app trained on their listings ("members")
  - 20% of users: the attacker's own reference data (never in the target)
  - 20% of users: held out, never seen by anyone ("strangers")
  - 100 members then ask to be forgotten.

For each training setup (one big model vs SISA with 5 or 10 shards) we report
accuracy on strangers, how long one deletion takes, and how well a membership
attack can still tell the forgotten users from strangers:
  - after "naive" deletion (files deleted, model untouched)
  - after SISA unlearning (affected shard retrained)
An AUC of 0.5 means the attacker can't tell them apart from strangers.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from forgetme.audit import auc, membership_scores, per_user  # noqa: E402
from forgetme.data import load_products, make_examples  # noqa: E402
from forgetme.unlearn import SISAModel  # noqa: E402

N_FORGET = 100
N_TIMED = 8
SEED = 7


def main(out_dir: str = "results"):
    ex = make_examples(load_products())
    classes = sorted({e.label for e in ex})
    users = sorted({e.user for e in ex})
    rng = np.random.default_rng(SEED)
    rng.shuffle(users)
    n = len(users)
    members = set(users[: int(0.6 * n)])
    ref_users = set(users[int(0.6 * n): int(0.8 * n)])
    strangers = set(users[int(0.8 * n):])
    forget_users = list(rng.choice(sorted(members), N_FORGET, replace=False))
    fset = set(forget_users)

    mem = [e for e in ex if e.user in members]
    ref = [e for e in ex if e.user in ref_users]
    stg = [e for e in ex if e.user in strangers]
    forgot = [e for e in mem if e.user in fset]
    kept = [e for e in mem if e.user not in fset]
    print(f"{len(ex)} listings, {len(classes)} classes; members {len(mem)} rows / {len(members)} users, "
          f"strangers {len(stg)} / {len(strangers)}, forget {len(forgot)} rows / {N_FORGET} users", flush=True)

    reference = SISAModel(classes, 1).fit(ref)

    def attack(model):
        out = {}
        for cal, refm in [("raw", None), ("calibrated", reference)]:
            s_f = per_user(forgot, membership_scores(model, forgot, refm))
            s_k = per_user(kept, membership_scores(model, kept, refm))
            s_s = per_user(stg, membership_scores(model, stg, refm))
            out[cal] = {
                "forgotten_vs_strangers": round(auc(list(s_f.values()), list(s_s.values())), 3),
                "kept_members_vs_strangers": round(auc(list(s_k.values()), list(s_s.values())), 3),
            }
        return out

    results = {"setup": {
        "listings": len(ex), "classes": len(classes), "users": n,
        "member_rows": len(mem), "stranger_rows": len(stg), "forgotten_users": N_FORGET,
        "forgotten_rows": len(forgot), "seed": SEED,
    }, "configs": {}}

    for S in [1, 5, 10]:
        name = "single model" if S == 1 else f"SISA {S} shards"
        print(f"== {name}", flush=True)
        model = SISAModel(classes, S).fit(mem)
        train_s = model.fit_seconds
        acc = float(np.mean(np.array(model.predict([e.text for e in stg])) == np.array([e.label for e in stg])))
        before = attack(model)

        # time single-user deletions (each one retrains only the shard that held that user)
        times = []
        for u in forget_users[:N_TIMED]:
            rids = {e.rid for e in forgot if e.user == u}
            if S == 1:
                t = time.perf_counter()
                model = SISAModel(classes, 1).fit([e for e in model.data[0] if e.rid not in rids])
                times.append(time.perf_counter() - t)
            else:
                times.append(model.forget(rids)["seconds"])
        rest = {e.rid for e in forgot if e.user in set(forget_users[N_TIMED:])}
        info = model.forget(rest)
        assert not info["still_contains"]
        after = attack(model)

        # exactness: SISA after deletions == fresh SISA trained without those users
        fresh = SISAModel(classes, S).fit(kept)
        exact = all(a.fingerprint() == b.fingerprint() for a, b in zip(model.shards, fresh.shards))
        acc_after = float(np.mean(np.array(model.predict([e.text for e in stg])) == np.array([e.label for e in stg])))

        results["configs"][name] = {
            "shards": S, "train_seconds": round(train_s, 1),
            "accuracy_on_strangers": round(acc, 4), "accuracy_after_forgetting": round(acc_after, 4),
            "seconds_per_deletion": round(float(np.mean(times)), 2),
            "attack_before_deletion": before, "attack_after_unlearning": after,
            "identical_to_retrain_from_scratch": bool(exact),
        }
        print(json.dumps(results["configs"][name], indent=1), flush=True)

    Path(out_dir).mkdir(exist_ok=True)
    Path(out_dir, "benchmark.json").write_text(json.dumps(results, indent=2))
    write_table(results, Path(out_dir, "benchmark.md"))


def write_table(r: dict, path: Path):
    lines = [
        "| Setup | Accuracy | Seconds per deletion | Attack AUC before (forgotten users) | Attack AUC after unlearning | Kept members after | Same as full retrain |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, c in r["configs"].items():
        b, a = c["attack_before_deletion"]["calibrated"], c["attack_after_unlearning"]["calibrated"]
        lines.append(
            f"| {name} | {c['accuracy_on_strangers']:.1%} | {c['seconds_per_deletion']} | "
            f"{b['forgotten_vs_strangers']} | {a['forgotten_vs_strangers']} | {a['kept_members_vs_strangers']} | "
            f"{'yes' if c['identical_to_retrain_from_scratch'] else 'no'} |"
        )
    path.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
