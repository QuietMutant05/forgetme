"""Benchmark data: product listings from Wayfair's public WANDS catalog.

Each listing (name + description) is one "uploaded document" and its product
class is the label the shared model learns. WANDS has no owner field, so
listings are split across simulated users at random with a fixed seed. The
text and labels are real; the users are simulated, and the README says so.
"""
from __future__ import annotations

import os
import urllib.request

import numpy as np
import pandas as pd

from .unlearn import Example

URL = "https://raw.githubusercontent.com/wayfair/WANDS/main/dataset/product.csv"


def load_products(path: str = "data/product.csv") -> pd.DataFrame:
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        urllib.request.urlretrieve(URL, path)
    return pd.read_csv(path, sep="\t")


def make_examples(df: pd.DataFrame, min_class_size: int = 30, n_users: int = 2000,
                  seed: int = 0, max_chars: int = 600) -> list[Example]:
    df = df.dropna(subset=["product_name", "product_class"]).copy()
    counts = df["product_class"].value_counts()
    df = df[df["product_class"].isin(counts[counts >= min_class_size].index)]
    rng = np.random.default_rng(seed)
    users = rng.integers(0, n_users, size=len(df))
    out = []
    for (_, r), u in zip(df.iterrows(), users):
        desc = r["product_description"] if isinstance(r["product_description"], str) else ""
        text = f"{r['product_name']}. {desc}"[:max_chars]
        out.append(Example(rid=f"p{r['product_id']}", user=f"user_{u:04d}", text=text, label=r["product_class"]))
    return out
