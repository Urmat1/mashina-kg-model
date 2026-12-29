# mashina.kg — Complete Dataset Guide

The **single source of truth** for the mashina.kg dataset: what the source is, how
every field is obtained, how the tables relate, and — most importantly — every trap
in the data that will silently corrupt an analysis if you do not know about it.

The companion [`code_guide.md`](code_guide.md) describes the code. The complete
column-by-column dictionary is generated with every build — in the card's feature
tables, in `features.json`, and **inside every Parquet file** as field metadata —
so this guide explains the *meaning* and the *pitfalls* rather than repeating every
column.

> **Where the numbers come from.** Fill rates and distributions in §5–§6 were
> measured in **November 2026** on **300 passenger-car ads drawn from the regular
> (non-promoted) part of the feed** (pages 120, 300 and 450 — ads created April to
> November 2026), plus a 77-ad sample spread over all 39 categories. They describe
> the *shape* of the data, not the exact contents of your crawl — the board changes
> daily. Board volumes in §2 are the live counts of the same day.

> **Private research dataset.** mashina.kg's `robots.txt` declares
> `Content-Signal: ai-train=no`. Use this data for analysis and teaching; do not
> train or fine-tune AI models on it, and do not redistribute it. It contains
> personal data (§6.10).

---

## Table of contents

1. [The source](#1-the-source)
2. [Volumes](#2-volumes)
3. [How the crawler works](#3-how-the-crawler-works)
4. [The data model](#4-the-data-model)
5. [Field reference](#5-field-reference)
6. [Pitfalls — read this before analysing](#6-pitfalls)
7. [Known limitations](#7-known-limitations)
8. [Recipes](#8-recipes)

---

## 1. The source

[mashina.kg](https://mashina.kg) is Kyrgyzstan's specialised vehicle marketplace.
Unlike a general board (lalafo), it is **structured**: a car's title is composed
from the site's own catalog (make → model → generation → modification), the form
offers fixed options for most attributes, each car gets a catalog technical spec,
and the site publishes its own verdict on whether the price is fair.

All data comes from the site's public JSON API (`api.mashina.kg`). The endpoints:

* **feed** `/ads/listings?category_id=<leaf>&page=N&size=100` — used to discover ads;
* **detail** `/ads/<slug>/detail` — the full ad: attributes, phones, seller card,
  dealer, price history, the market-price estimate;
* **characteristic** `/ads/slug/<slug>/characteristic` — the catalog spec;
* **options** `/ads/<attribute>/options` — the make / model / generation catalog;
* **comments** `/ads/<id>/comments`.

### Two classification axes

Every listing is classified by the **leaf category** it was crawled from — never by
its text:

| column | values | meaning |
|---|---|---|
| `section` | `car`, `commercial`, `spec`, `moto`, `parts`, `services`, `buy` | the top-level section |
| `deal` | `sale`, `service`, `buy` | an offer to sell / a service offered / a **wanted** ad |
| `category_slug` | `car`, `trucks`, `tires`, `repair`, … | the leaf (39 of them) |

`deal = buy` (category «Куплю») are **buyers**, not sellers — exclude them from any
price analysis of the market (§6.7).

---

## 2. Volumes

The board held **90 006 ads** on the day of measurement; the taxonomy covers every
one of them (the 39 leaves sum exactly to the site's total).

| section | ads | biggest leaves |
|---|---:|---|
| `car` | 54 768 | one leaf: «Легковые» |
| `parts` | 29 097 | spare parts 27 355 · cars for parts 334 · plates 341 · tyres 328 · rims 315 · accessories 360 |
| `commercial` | 2 960 | light commercial 1 606 · trucks 837 · tractor units 277 · trailers 136 · buses 104 |
| `services` | 1 418 | repair 304 · cargo 222 · other 213 · tow trucks 211 · rental 154 |
| `moto` | 673 | motorcycles 432 · ATVs 98 · scooters 90 · snowmobiles 50 |
| `spec` | 662 | excavators 244 · cranes 101 · agricultural 97 · construction 84 |
| `buy` | 428 | «Куплю» (wanted) |

Photos: ~8 per car ad (mean 7.9, median 8, max 24; 5 % have none); fewer elsewhere.
The whole board is on the order of **650 000 photos** (an estimate from samples).

---

## 3. How the crawler works

* **Discovery walks each leaf category's feed** (100 ads per page). The feed has no
  cap, so the whole board is reachable. A block of **promoted ads always comes
  first** (§6.12); the rest is ordered by creation time.
* **The vehicle catalog** (makes, models in use, generations) is downloaded once and
  used to recover `model` and `generation` from titles (§6.2).
* **Each ad's detail** is fetched once; its **spec** once per distinct modification;
  its **comments** only if it has any; its photos in the configured rendition.
* Everything is resumable; keys are the site's own ids, stable across crawls.

---

## 4. The data model

```
listings ──┬── user_id        ──→ users           seller accounts
           ├── dealer_id      ──→ dealers         dealer showrooms
           ├── spec_id        ──→ specs           catalog technical spec
           ├── make_id        ──→ makes           ┐
           ├── model_id       ──→ models          ├ vehicle catalog (join WITH category_id)
           └── generation_id  ──→ generations     ┘

images         ── listing_id ──→ listings.ad_id   photos (+ dHash)
price_history  ── listing_id ──→ listings.ad_id   price edits
comments       ── listing_id ──→ listings.ad_id   public comments
models         ── make_id    ──→ makes.make_id
```

### Keys

| Table | PK | Origin | Stable? |
|---|---|---|---|
| `listings` | `ad_id` | mashina's listing id | yes |
| `users` | `user_id` | mashina's account id | yes |
| `dealers` | `dealer_id` | mashina's dealer id | yes |
| `specs` | `spec_id` | sha1 of «category \| title \| modification» | yes (deterministic) |
| `price_history` | `change_id` | «ad_id:changed_time» | yes |
| `comments` | `comment_id` | mashina's comment id | yes |
| `makes` / `models` / `generations` | `*_key` | «category_id:option_id» | yes |
| `images` | `foto_id` | uuid4 (ours) | per crawl |

**Catalog ids are per category.** Mercedes-Benz is one option id in the car catalog
and another in the light-commercial one, so join `listings` to `makes` on
**`(category_id, make_id)`** — or on `make_key = f"{category_id}:{make_id}"`.

### Why users and dealers have no separate crawl
The API embeds the seller card (`user_short`) and the dealer object in every ad, so
these tables are de-duplicated from the listings. Seller profile pages are
disallowed by `robots.txt` and are not crawled. The card carries reply statistics
(`reply_percentage`, `reply_time`) — the reputation signal.

---

## 5. Field reference

Field names are English; values stay in the original Russian. Only the columns that
need explaining are listed; **every** column is described in `features.json`.

### 5.1 `listings` — identity, price, place

| Field | Fill | Notes |
|---|---:|---|
| `ad_id`, `slug`, `url` | 100 % | `url` = https://mashina.kg/details/`slug` |
| `section`, `deal`, `category_*` | 100 % | from the category — §1 |
| `title`, `description` | 100 % / most | car titles are catalog-composed |
| `price_kgs` | 100 % of cars | **the comparable price** — §6.1 |
| `price_usd` | 100 % of cars | the site's conversion, one rate for all |
| `price`, `currency` | — | the `is_original` price; `currency` was KGS on every ad sampled |
| `price_change_count` | — | 24 % of car ads had ≥ 1 edit — see `price_history` |
| `credit_monthly_payment_kgs` | 91 % | the site's partner loan offer — **derived from the price** (§6.11) |
| `region` / `region_code` | 100 % | oblast **or country** — §6.4 |
| `city`, `city_slug` | 100 % | |

### 5.2 `listings` — the vehicle

| Field | Fill (cars) | Notes |
|---|---:|---|
| `make`, `make_id` | 100 % | attribute, or matched from the title |
| `model`, `model_id` | 100 % | **recovered from the title** — §6.2 |
| `generation`, `generation_id` | 99 % | full catalog name «Make Model Gen» |
| `generation_year_from/to` | 99 % | production years of the generation (`to` null = current) |
| `modification` | 100 % | «2.0d AT (163 л.с.) 4WD» |
| `catalog_match` | 100 % | `generation` 99.3 %, `model` 0.7 % in the sample |
| `year` | 100 % | median 2020, range 1988–2026; inside the generation's span on 293/293 checked |
| `mileage`, `mileage_unit`, `mileage_km` | 100 % | §6.3 |
| `engine_volume_l` | 94 % | **parsed from `modification`** (EVs have none) — §6.9 |
| `horse_power` | 100 % | **parsed from `modification`**; EV kW → metric hp |
| `body_type` | 100 % | внедорожник 5 дв. 44 %, седан 33 %, хэтчбек 5 дв. 8 %, минивэн 5 % |
| `fuel` | 100 % | бензин 71 %, гибрид 14 %, дизель 9 %, электро 5 %, газ 1 % |
| `transmission` | 100 % | автомат 68 %, вариатор 12 %, механика 12 %, робот 8 % |
| `drive` | 100 % | передний 55 %, полный 36 %, задний 9 % |
| `steering_wheel` | 100 % | Слева 92 %, **Справа 8 %** (Japanese imports) |
| `color` | 100 % | |
| `condition` | 100 % | Хорошее 48 %, Идеальное 28 %, Новое 23 %, Аварийное ~1 % |
| `availability` | 100 % | В наличии 76 %, **На заказ 12 %, В пути 12 %** — §6.4 |
| `registration_country` | 100 % | Кыргызстан 66 %, Не стоит на учёте 22 %, Другая страна 10 % |
| `customs_cleared` | 76 % | true 63 %, false 13 %, missing 24 % |
| `tax_paid`, `inspection_passed` | 34 % / 28 % | sparse switches — missing ≠ false |
| `exchange` | 48 % | Обмен не предлагать / Рассмотрю варианты / С доплатой … |
| `options_*` | 18 % (safety) | multi-select **lists**; rarely filled |
| `vin`, `license_plate` | 9 % / 20 % | PII |
| `spec_id` | 98 % | → `specs` |

`synonyms` are already collapsed: commercial vehicles call the same attributes
`fuel_c`, `gear_box_c`, `drive_type_c` — they land in `fuel`, `transmission`,
`drive` too, so one column works across sections.

### 5.3 `listings` — the market estimate, seller, engagement, status

| Field | Fill | Notes |
|---|---:|---|
| `market_price_position` | 80 % | `fair` 46 %, `above_market` 21 %, `below_market` 14 %, null 20 % |
| `market_price_low/high` | 80 % | the band the site judged against (in USD) |
| `price_vs_market_pct` | 80 % | % from the site's estimate (−20 = 20 % cheaper) |
| `seller_type` | 100 % | private 72 %, dealer 28 % (site analytics) |
| `dealer_id` | 28 % | → `dealers` |
| `is_verified_seller` | 100 % | 31 % verified — taken from the feed |
| `phones` | 100 % | list — PII |
| `views`, `favorites`, `contacts`, `messages`, `complaints`, `comments_count` | 100 % | snapshot counters; medians 2 600 / 2 / 4 |
| `has_promotion`, `promotions`, `promotions_raw` | — | 0 % in the regular feed, ~100 % in the promoted block |
| `created_at`, `updated_at`, `upped_at` (+ `_time`) | 100 % | ISO +06:00 and Unix seconds |
| `attributes_raw` | 100 % | JSON — every attribute untouched |

### 5.4 Other sections

* **commercial / spec / moto** — `make` and `model` are matched from the title
  («КамАЗ 65115», «Zoomlion ZTC550V», «Honda VT 750»): `catalog_match = model`.
  No generations. Year, mileage, fuel, condition, registration as for cars.
* **parts** — free-text titles; `make` / `model` / `generation` only when the seller
  filled them (`catalog_match = attribute`). Tyres and rims add `tire_width`,
  `tire_profile`, `tire_diameter`, `tire_type`, `rim_diameter`, `rim_pcd`, `rim_type`.
* **services** — title, description, price, region/city, seller; little else.
* **buy** — wanted ads: title, description, region/city, often no price.

### 5.5 `specs`

One row per distinct modification (catalog data, ~70 columns). Fill in the sample:
`length_mm` 99 %, `engine_power_hp` 98 %, `engine_displacement_cc` 95 %,
`curb_weight_kg` 94 %, `fuel_tank_l` 89 %, `fuel_mixed_l_100km` 80 %,
`max_speed_kmh` 77 %, `acceleration_0_100_s` 68 %. Numeric columns are floats;
`seats` («5, 7»), `tire_sizes`, `bore_stroke_mm` stay text; `image_urls` are the
catalog's series photos; `sections_raw` keeps the original Russian.

### 5.6 `users`, `dealers`

`users`: `name`, `is_business_account` (11 %), `reply_percentage` (median 50),
`reply_time` + `reply_time_unit`, `rating`, `site_ads_count` (the site's count),
`registered_at`, `last_seen_at`, `phones`, and the derived `ads_count`.

`dealers`: name, official flag, address and coordinates, phones, website, socials
and opening hours (JSON), subscription `tariff`, its own `currency_rate`, and the
derived `ads_count`.

### 5.7 `price_history`

One row per price edit: `changed_at`, `initial_price`, `current_price`, `currency`,
`price_difference` (negative = a drop). Join on `listing_id`.

### 5.8 `makes`, `models`, `generations`

The catalog itself — useful as dimension tables and for its own sake: `generations`
has production years and catalog photos for ~7 200 car generations; `models` holds
only the models of makes that occurred on the board.

### 5.9 `images`

| Field | Notes |
|---|---|
| `foto_id` | PK, uuid4 |
| `listing_id`, `position`, `is_main` | order on the ad; 0 = cover |
| `variant`, `url`, `url_small/medium/large` | which rendition was downloaded + all three URLs |
| `width`, `height`, `file_size` | measured — sizes vary (most common 675×900 and 1200×900 in `large`) |
| `dhash` | 64-bit perceptual hash — near-duplicate photos across ads |
| `source_hash` | the API's upload hash — byte-identical files only |
| `image` | HF `Image` feature (decodes to PIL) |

---

## 6. Pitfalls

Every item below is a real property of this source, seen in the samples.

### 6.1 🔴 Compare on `price_kgs` — and know what `price_usd` is
The site stores prices in **som**: `currency` was `KGS` on every one of the 377 ads
sampled across all sections. `price_usd` is the site's *own conversion* at **one
site-wide rate** (87.45 KGS/USD in Nov 2026) — not a dollar price the seller set,
and it moves with the rate between crawls. Dealers keep their own rate in
`dealers.currency_rate`. Use `price_kgs` for comparisons within one crawl; for a
time series, deflate it yourself.

### 6.2 🔴 `model` and `generation` are recovered, not served
The API gives a car's `make` and `modification` — **not** its model or generation.
They are matched from the catalog-composed title against the site's own catalog
(longest prefix, whole words). In the sample 99.3 % matched down to the generation
and the rest to the model; no car was left unmatched. Always keep `catalog_match` in
view, and note:

* `generation` is the **full catalog name** («Toyota Camry XV70 Рестайлинг»), so it
  is unique on its own — group by it directly;
* for **parts**, make/model/generation are seller-filled attributes and mean "fits"
  (the car the part is for), not "is";
* the catalog name of a model is the site's spelling («E-Класс», «1 серии»).

### 6.3 🔴 Mileage: units, new cars, and impossible values
`mileage` is the number as entered and `mileage_unit` its unit (`km` | `mi`);
**`mileage_km` is the comparable column**. A quarter of the sample (78/300) shows
**under 1 000 km** — largely new cars (`condition = Новое`, 23 %) and imports — and
11 ads show exactly 0. Treat «0 km» on a 2012 car as missing. Filter to a plausible
band per model age before fitting anything.

### 6.4 🔴 `region` can be a country — and the car may not be here
For a car sold «на заказ» the seller picks the **country it is in**: Корея, Китай,
ОАЭ, США, Япония… `region_code = abroad` for **23 %** of the regular car sample.
`availability` says the same thing from another angle: **В наличии 76 %, В пути
12 %, На заказ 12 %**. Prices of cars abroad exclude delivery and customs, so a car
in Seoul and the same car in Bishkek are not the same product. Split on
`region_code == "abroad"` or on `availability` before comparing prices.

### 6.5 🔴 Specs describe the modification, not the car for sale
`specs` is catalog data shared by every ad of that modification: the official
length, power and consumption — not a measurement of this vehicle, and not what the
seller claims. `seats` can be a list («5, 7»). Spec numbers on the site sometimes
read «-»; they are null here.

### 6.6 🔴 `deal = buy` and `services` are not offers to sell
«Куплю» rows are people *looking for* a car. Services prices are rates or «from»
prices, and parts / services / wanted ads often have **no price at all** (18 % of
the cross-section sample — all in those sections). Filter on `section` and `deal`
first.

### 6.7 🔴 Target leakage — read this before predicting price
Several columns are **computed from the price** by the site. Using them as features
in a price model leaks the target:

* `market_price_position`, `market_price_low`, `market_price_high`,
  `price_vs_market_pct` — the site's verdict *on this price*;
* `credit_monthly_payment_kgs`, `credit_price_text`, `credit_min_down_payment_pct`
  — the loan offer *for this price*;
* `price_usd` — the same price in another currency;
* `price_history` rows — earlier prices of the same ad.

Drop them from the feature set. (`market_price_low/high` are fine as a *baseline to
beat*: how good is your model compared with the site's own estimate?)

### 6.8 🟡 Dealers, re-posts and duplicates
28 % of car ads come from dealers (`seller_type`), and dealers re-post. The same car
can appear under several `ad_id`s. Dedupe on the cover photo's `dhash` (Hamming ≤
~10 of 64) or on `(make, model, year, mileage_km, user_id)` before counting "cars on
the market". Use `seller_type` / `users.ads_count` to separate the two populations —
they price differently.

### 6.9 🟡 `engine_volume_l` / `horse_power` are parsed from `modification`
Car payloads have no volume or power attribute; both are parsed from the catalog's
modification name («40i 3.0 AT (340 л.с.) 4WD» → 3.0 L, 340 hp). Electric cars state
power in kW («Electro AT (210 кВт)») — converted to metric hp (×1.36) — and have no
volume (null, not 0). For other sections these columns are what the seller entered.
`specs.engine_displacement_cc` / `engine_power_hp` are the catalog's own numbers.

### 6.10 🔴 Personal data is present
`phones` (on every ad), `seller_name`, `user_id`, `users.name/phones/address/
last_seen_at`, `vin`, `license_plate`, and comment texts. Every such column is
flagged `pii` in the dictionary and in the Parquet metadata. Drop or hash them
before sharing anything derived from this dataset.

### 6.11 🟡 Sparse switches: missing is not false
`customs_cleared` (76 % filled), `tax_paid` (34 %), `inspection_passed` (28 %),
`exchange` (48 %), `options_*` (≤ 18 %) are optional on the form. A null means "the
seller did not say", not "no".

### 6.12 🟡 The promoted block
The feed always shows a block of **promoted** ads first (pages 1–5 of cars in Nov
2026: ~100 % promoted, created any time from February to November), then everything
else by creation date. Two consequences: a small `LIMIT` crawl samples only the
promoted block (pricier, more dealers, less abroad: median 2.09 M som vs 1.26 M in
the regular feed); and `has_promotion` / `promotions` are ~0 % in the regular feed —
promotion is a property of a minority of ads, concentrated at the top.

### 6.13 🟡 Repaired text quirks
A few form values arrive broken and are repaired by the parser: the `"-1"` sentinel
("not chosen") becomes null, and a serialised option object
(«{name: Кыргызстан, category_ids: [1, 2, …]}» or «Не стоит на учёте,
category_ids: […]») becomes its label. `attributes_raw` still holds what was served.

### 6.14 🟢 Timestamps are absolute
`created_at` / `updated_at` / `upped_at` are ISO strings in Bishkek time (+06:00)
with Unix-seconds mirrors (`*_time`). `upped_at` is the last bump to the top of the
feed — an ad's *age* is `created_at`, its *visibility* `upped_at`.

---

## 7. Known limitations

| Limitation | Detail |
|---|---|
| **Snapshot, not history** | Counters, prices and promotions change daily; keys are stable — re-crawl and diff. `price_history` is the site's own record of edits. |
| **Comments are rare** | none in ~700 recon ads; the parser is defensive and keeps the raw object. |
| **Specs: cars, some motorcycles** | other sections have no `characteristic`; some modifications have none either (`spec_id` null). |
| **No motorcycle generations** | the moto catalog lists `generation` but serves an empty list (Nov 2026). |
| **No seller profiles** | `robots.txt` disallows `/users/`; seller fields come from the card embedded in ads. |
| **Models in use only** | `models` contains the models of makes seen on the board, not the whole catalog. |
| **Wanted ads mixed in** | kept as `deal = buy`; filter them out of market analyses. |

---

## 8. Recipes

```python
from datasets import load_dataset

ads    = load_dataset("<repo>", "listings", split="train").to_pandas()
specs  = load_dataset("<repo>", "specs",    split="train").to_pandas()
images = load_dataset("<repo>", "images",   split="train")
```

**What does a column mean?** (no internet needed)

```python
import pyarrow.parquet as pq
for f in pq.read_schema("data/listings.parquet"):
    print(f"{f.name:<28} {f.metadata[b'description'].decode()}")
```

**Cars for sale in Kyrgyzstan, comparable prices (§6.1, §6.4, §6.6):**

```python
cars = ads[(ads.section == "car") & (ads.deal == "sale")
           & (ads.region_code != "abroad") & ads.price_kgs.notna()]
```

**Median price by model, with a minimum count:**

```python
by_model = (cars.groupby(["make", "model"]).price_kgs
                .agg(["count", "median"]).query("count >= 30")
                .sort_values("count", ascending=False))
```

**Depreciation curve, cleaned (§6.3):**

```python
ok = cars[cars.mileage_km.between(1_000, 500_000) & cars.year.between(1995, 2026)]
curve = ok.assign(age=2026 - ok.year).groupby("age").price_kgs.median()
```

**Join the technical spec and add power-to-weight:**

```python
cs = cars.merge(specs, on="spec_id", how="left", suffixes=("", "_spec"))
cs["hp_per_tonne"] = cs.engine_power_hp / (cs.curb_weight_kg / 1000)
```

**A leakage-free feature set for price prediction (§6.7):**

```python
LEAKY = ["price", "price_usd", "market_price_position", "market_price_low",
         "market_price_high", "price_vs_market_pct", "credit_monthly_payment_kgs",
         "credit_price_text", "credit_short_price_text", "credit_min_down_payment_pct"]
PII = ["phones", "seller_name", "user_id", "vin", "license_plate"]
X = cars.drop(columns=[c for c in LEAKY + PII if c in cars] + ["price_kgs"])
y = cars.price_kgs
```

**…and the site's estimate as the baseline to beat:**

```python
mid = (cars.market_price_low + cars.market_price_high) / 2 * 87.45   # band is in USD
mape_site = ((mid - cars.price_kgs).abs() / cars.price_kgs).median()
```

**Dealer vs private price premium for the same model-year:**

```python
prem = (cars.groupby(["make", "model", "year", "seller_type"]).price_kgs.median()
            .unstack("seller_type").dropna())
(prem.dealer / prem.private).describe()
```

**Deduplicate re-posted cars by cover photo (§6.8):**

```python
from mashina_parser.utils import hamming
covers = [(im["ad_id"], im["dhash"]) for im in images if im["is_main"] and im["dhash"]]
dupes = [(a, b) for i, (a, ha) in enumerate(covers) for b, hb in covers[i+1:]
         if hamming(ha, hb) <= 8]          # O(n²): bucket by a dhash prefix at scale
```

**A make-classification image set** — the catalog gives a free label:

```python
label = dict(zip(ads.ad_id, ads.make))
pairs = [(im["image"], label[im["ad_id"]]) for im in images
         if im["is_main"] and im["ad_id"] in label]
```

**Price edits: who cuts prices, and by how much:**

```python
ph = load_dataset("<repo>", "price_history", split="train").to_pandas()
drops = ph[ph.price_difference < 0]
drops.merge(ads[["ad_id", "seller_type"]], left_on="listing_id", right_on="ad_id") \
     .groupby("seller_type").price_difference.describe()
```
