"""Dataset card (README.md) for the HuggingFace repository.

Rendered from the run: the scope that was crawled, the subsets that exist, per-
section row counts and — the part students use most — a **feature table for every
subset**, generated from the same data dictionary that is embedded in the Parquet
field metadata (``dataset/schema.py``).  The card and the files cannot disagree.
"""

from __future__ import annotations

from collections import Counter

from ..config import Config

DESCRIPTIONS: dict[str, str] = {
    "listings": "one row per advertisement, every attribute flattened into columns",
    "users": "seller accounts (from the seller card embedded in each ad)",
    "dealers": "dealer showrooms (from the dealer object embedded in their ads)",
    "specs": "catalog technical specs, one per distinct modification (cars, some motorcycles)",
    "price_history": "every recorded price edit of an ad",
    "comments": "public comments under ads",
    "makes": "vehicle catalog: makes per category",
    "models": "vehicle catalog: models of the makes in use",
    "generations": "vehicle catalog: generations with production years (cars, motorcycles)",
    "images": "listing photos, embedded as a HF `Image` feature (+ perceptual hash)",
}

RELATIONS = [
    ("users", "listings.user_id        -> users.user_id"),
    ("dealers", "listings.dealer_id      -> dealers.dealer_id"),
    ("specs", "listings.spec_id        -> specs.spec_id"),
    ("makes", "listings.make_id        -> makes.make_id        (with category_id)"),
    ("models", "listings.model_id       -> models.model_id      (with category_id)"),
    ("generations", "listings.generation_id  -> generations.generation_id"),
    ("models", "models.make_id          -> makes.make_id"),
    ("images", "images.listing_id       -> listings.ad_id"),
    ("price_history", "price_history.listing_id -> listings.ad_id"),
    ("comments", "comments.listing_id      -> listings.ad_id"),
]


def build_card(counts: dict[str, int], subsets: list[str], config: Config,
               dictionary: dict[str, list[dict]], sections: Counter) -> str:
    taxonomy = config.taxonomy
    configs = "".join(
        "  - config_name: {name}\n"
        "    data_files:\n"
        "      - split: train\n"
        "        path: data/{pattern}\n".format(
            name=name, pattern=f"{name}-*.parquet" if name == "images" else f"{name}.parquet")
        for name in subsets
    )
    rows = "\n".join(
        f"| `{name}` | {counts.get(name, 0):,} | {DESCRIPTIONS.get(name, '')} |" for name in subsets
    )
    section_rows = "\n".join(
        f"| `{name}` | {n:,} |" for name, n in sections.most_common() if name
    )
    relations = "\n".join(text for subset, text in RELATIONS if subset in subsets)
    features = "\n\n".join(_feature_table(name, dictionary.get(name, [])) for name in subsets)
    guide_note = (
        "\nThe long-form guide — how every field is obtained and every pitfall of the "
        "source — is in `DATASET_GUIDE.md`.\n" if taxonomy.guide else ""
    )
    scope = ", ".join(f"`{s}`" for s in (config.scope.sections or []))
    variant = config.images.variant

    return f"""---
language:
  - ru
  - ky
license: other
pretty_name: "mashina.kg — {taxonomy.title}"
task_categories:
  - tabular-regression
  - tabular-classification
  - image-classification
tags:
  - mashina
  - kyrgyzstan
  - vehicles
  - used-cars
configs:
{configs}---

# mashina.kg — {taxonomy.title}

Scraped from [mashina.kg]({taxonomy.site_url}), Kyrgyzstan's specialised vehicle
marketplace — passenger cars, commercial vehicles, special machinery, motorcycles,
parts and services. **Field names are English; values are kept in the original
language (Russian).** Sections in this build: {scope}.

> **Private research dataset — terms of use.** mashina.kg's `robots.txt` declares
> `Content-Signal: search=yes, ai-train=no, use=reference`. This dataset was built
> for teaching and research *analysis* and is kept private. Do **not** use it to
> train or fine-tune AI models, and do not redistribute it. It contains personal
> data (seller names, phone numbers) — columns flagged `pii` below.

## Subsets

| subset | rows | description |
|---|---:|---|
{rows}

### Listings per section

| section | listings |
|---|---:|
{section_rows}

## Relations

```
{relations}
```

Keys are mashina's own ids (`ad_id`, `user_id`, `dealer_id`, catalog option ids), so
they are **stable across crawls** — two snapshots can be diffed and joined.

## Usage

```python
from datasets import load_dataset

ads    = load_dataset("<repo>", "listings", split="train")
specs  = load_dataset("<repo>", "specs",    split="train")
images = load_dataset("<repo>", "images",   split="train")   # decoded PIL images
images[0]["image"]
```

Every column's description is also embedded in the Parquet files themselves:

```python
import pyarrow.parquet as pq
schema = pq.read_schema("data/listings.parquet")
print(schema.field("price_kgs").metadata[b"description"].decode())
```

and in machine-readable form in `features.json`.

## Read before you analyse

* **Compare on `price_kgs`.** The site stores prices in som; `price_usd` is its own
  conversion at one site-wide rate, not a dollar price the seller set. Dealers'
  private rates are in `dealers.currency_rate`.
* **`model` / `generation` are recovered, not served.** The API gives a car's `make`
  and `modification` but not its model; they are matched from the catalog-composed
  title. `catalog_match` says how deep the match went; null means no match.
* **`section` / `deal` come from the category**, never from the text. `deal = buy`
  rows are *wanted* ads (buyers), not offers.
* **`region` can be a country.** Vehicles sold «на заказ» are still abroad:
  `region_code = abroad`.
* **Mileage has units.** `mileage` is as entered, `mileage_unit` km|mi;
  `mileage_km` is the comparable number.
* **Target leakage.** `market_price_*`, `price_vs_market_pct` and the `credit_*`
  columns are computed *from the price* by the site — drop them when predicting it
  (keep the market band as a baseline to beat). See the guide, §6.7.
* **Specs belong to the modification, not the car.** `specs` is catalog data shared
  by every ad of a modification — not a measurement of the vehicle for sale.
* **Images are the `{variant}` rendition** (webp, fitted inside a fixed box — real
  sizes vary; see `width` / `height`). `dhash` finds the same
  photo re-posted across ads; `source_hash` only finds byte-identical uploads.
* **Snapshot, not history.** Counters and prices change daily; `price_history` is
  the site's record of edits, and keys are stable for re-crawls.
{guide_note}
## Features

{features}
"""


def _feature_table(subset: str, columns: list[dict]) -> str:
    lines = [f"### `{subset}`", "", "| column | type | source | description |", "|---|---|---|---|"]
    for c in columns:
        pii = " **PII**" if c.get("pii") else ""
        desc = str(c.get("description", "")).replace("|", "\\|").replace("\n", " ")
        typ = str(c.get("type", "")).replace("|", "\\|")
        lines.append(f"| `{c['column']}` | `{typ}` | {c.get('source', '')}{pii} | {desc} |")
    return "\n".join(lines)
