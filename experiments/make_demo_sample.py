"""Cut a small sample of WANDS (MIT license) for the web demo, so the demo
starts in seconds without downloading the 90 MB catalog."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from forgetme.data import load_products  # noqa: E402

CLASSES = ["Beds", "Area Rugs", "Accent Chairs", "Coffee & Cocktail Tables", "Table Lamps",
           "Bar Stools", "Wall Art", "Dining Tables", "Bookcases", "Ceiling Fans",
           "Bathroom Vanities", "Outdoor Lounge Chairs", "Mirrors", "Throw Pillows", "Desks"]

df = load_products()
df = df[df["product_class"].isin(CLASSES)].dropna(subset=["product_name"])
df["product_description"] = df["product_description"].fillna("").str.slice(0, 400)
parts = [g.sample(min(len(g), 80), random_state=0) for _, g in df.groupby("product_class")]
sample = pd.concat(parts)[["product_id", "product_name", "product_class", "product_description"]]
Path("data").mkdir(exist_ok=True)
sample.to_csv("data/demo_listings.csv", index=False)
print(len(sample), sample.product_class.value_counts().to_dict())
