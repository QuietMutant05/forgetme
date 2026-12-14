"""The sample world used by the web demo: a small AI shopping assistant with 30
simulated sellers already in it, built from public WANDS product listings.

Every visitor gets a fresh copy, so nothing one visitor does is seen by another.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from .app import ForgetMeApp
from .policy import DAY
from .unlearn import Example

DATA = Path(__file__).resolve().parents[2] / "data" / "demo_listings.csv"
ME = "you"

# Made-up details for the demo. The ID and card numbers only pass their checksums so the scanner can find them.
PERSONAL_NOTE = (
    "Delivery note: send the bed to Asha Verma, call +91 98765 43210 or mail asha.verma@example.com. "
    "Paid with card 4111 1111 1111 1111, PAN ABCDE1234F, UPI asha@okhdfc, Aadhaar 4918 3726 5017."
)


@lru_cache(maxsize=1)
def listings() -> pd.DataFrame:
    return pd.read_csv(DATA).sample(frac=1.0, random_state=0).reset_index(drop=True)


def text_of(r) -> str:
    desc = r.product_description if isinstance(r.product_description, str) else ""
    return f"{r.product_name}. {desc}".strip()


def build_world(n_users: int = 30, n_reference: int = 200, n_strangers: int = 150, seed: int = 0) -> dict:
    """A fresh app with simulated sellers and public reference data. About 2 seconds."""
    df = listings()
    classes = sorted(df["product_class"].unique())
    rows = list(df.itertuples())
    reference = [Example(f"ref{r.product_id}", "public", text_of(r), r.product_class) for r in rows[:n_reference]]
    strangers = [Example(f"new{r.product_id}", "public", text_of(r), r.product_class)
                 for r in rows[n_reference:n_reference + n_strangers]]
    others, mine = rows[n_reference + n_strangers:790], rows[790:]
    app = ForgetMeApp(classes, n_shards=5, reference=reference, strangers=strangers)
    rng = np.random.default_rng(seed)
    by_user: dict[str, list] = {}
    for r in others:
        by_user.setdefault(f"seller_{rng.integers(0, n_users):02d}", []).append(r)
    for u, rs in sorted(by_user.items()):
        app.upload(u, [(f"listing_{r.product_id}.txt", text_of(r), r.product_class) for r in rs], now=0)
        app.grant(u, "answer_questions", 0, 90)
        if rng.random() < 0.8:
            app.grant(u, "improve_model", 0, 60)
        if rng.random() < 0.5:
            app.grant(u, "analytics", 0, 30)
    app.train(now=0.5 * DAY, job="nightly-train-0")
    return {"app": app, "now": 1 * DAY, "mine": mine, "cert": None, "train_runs": 1, "loaded_samples": False}


def sample_files(world: dict, n: int = 14) -> list[tuple[str, str, str | None]]:
    files = [(f"listing_{r.product_id}.txt", text_of(r), r.product_class) for r in world["mine"][:n]]
    files.append(("delivery_note.txt", PERSONAL_NOTE, None))
    return files
