# Code Guide — for maintainers

This document explains **how the mashina.kg scraper is built and why**, module by
module. Read it before changing anything.

The companion document, [`mashina_dataset.md`](mashina_dataset.md), describes the
*data*. This one describes the *code that produces it*.

The engine descends from the lalafo.kg scraper (itself a descendant of the house.kg
one) — same layering, same append-only-JSONL resumability, same "one file for every
site constant" rule. What is genuinely new is the **vehicle catalog matcher**, the
**per-modification spec cache** and the **embedded data dictionary**; what is
genuinely *gone* is the Cloudflare bypass. Those get the most attention below.

---

## Table of contents

1. [Design principles](#1-design-principles)
2. [Package layout](#2-package-layout)
3. [The API, and why there is no browser](#3-the-api)
4. [Execution flow](#4-execution-flow)
5. [Module reference](#5-module-reference)
6. [Discovery without a feed cap](#6-discovery)
7. [Recovering model and generation](#7-the-vehicle-catalog)
8. [Specs: once per modification](#8-specs)
9. [Multiprocessing](#9-multiprocessing)
10. [The embedded data dictionary](#10-the-data-dictionary)
11. [Common maintenance tasks](#11-common-maintenance-tasks)
12. [Failure modes and debugging](#12-failure-modes-and-debugging)

---

## 1. Design principles

Seven rules shaped every decision. If you change the code, keep them.

### 1.1 Constants live in one place — and site ≠ section
Everything true of the **site** (endpoints, headers, image renditions, region codes,
spec labels) is in `constants.py`. Everything true of a **section** — its leaf
categories, behaviour flags and the attribute map — is in the taxonomy YAML
(`configs/categories/mashina.yaml`), loaded by `taxonomy.py`. mashina **will** move
an endpoint or rename an attribute slug; either way the fix is one file.

### 1.2 Never lose data you cannot re-derive
An attribute slug the taxonomy does not list is **normalised, not dropped**, with a
kind inferred from the API's own `data_type` / `input_type`. The untouched attribute
list is kept as `attributes_raw`; the untouched spec sections as `sections_raw`; the
untouched comment as `raw`. Every id mashina exposes is stored.

### 1.3 Resumability is the architecture
Records are appended to JSONL the instant they are parsed; nothing accumulates in
memory; every table indexes its keys on start-up and the crawler skips what it
already has. Discovery, the catalog and detail-fetching are **separate** resumable
stages. Even negative answers are remembered (`state/`): a spec that does not exist,
an ad that was removed, an option list that was empty.

### 1.4 The crawl stream is the source of truth for classification
`section` and `deal` come from the **leaf category** being walked, never from text.

### 1.5 Recovered is not guessed
`model` and `generation` are not in the car payload, so they are *recovered* — but
only by exact, whole-word, longest-prefix matches against the site's own catalog.
No fuzzy matching, no heuristics on free text. A title that matches nothing gets
nulls, and `catalog_match` records exactly how deep each match went.

### 1.6 Parsers never touch the network; the crawler never parses
`parsers/` take a decoded JSON object and return records — which is why they are
unit-tested offline against saved payloads. `crawler/` does all the I/O.

### 1.7 Every column explains itself
A column without a description is a bug. `dataset/schema.py` documents the core
fields, the taxonomy documents attributes, `SPEC_LABELS` documents spec columns,
and anything left over gets an honest generic description. The builder embeds all
of it in the output (§10).

---

## 2. Package layout

```
mashina_parser/
├── constants.py       API contract, image renditions, regions, spec labels ← patch here
├── taxonomy.py        leaf categories + flags, attribute map (column/kind/description)
├── catalog.py         renders / refreshes the taxonomy from the live category tree
├── config.py          typed configuration (dataclasses ← configs/<name>.yaml)
├── http_client.py     requests client: per-thread sessions, retries, 429 backoff
├── models.py          the dataset records (10 tables)
├── storage.py         append-only JSONL tables + image store              ← resume
├── validate.py        integrity checks + coverage report
├── cli.py             entry points (crawl / build / validate / probe / categories)
│
├── utils/             site-agnostic helpers
│   ├── text.py        Transliterator, column_name, clean_text
│   ├── numbers.py     to_int, to_float (thousands separators, "-" → None)
│   ├── time.py        iso_to_epoch, now_iso
│   └── images.py      inspect_image (size + dHash), hamming
│
├── parsers/           JSON -> records — the only modules that know the payloads
│   ├── listing.py     ListingParser: detail -> Listing + user + dealer + history + images
│   ├── vehicle.py     VehicleCatalog matcher, option rows, parse_modification
│   ├── spec.py        SpecParser: characteristic -> Spec; spec_key / spec_id
│   └── comments.py    parse_comments (defensive)
│
├── crawler/           stages + orchestration — the only modules that do I/O
│   ├── id_collector.py     Stage 1  (feed paging per leaf, re-walk passes)
│   ├── vehicle_catalog.py  Stage 1b (makes / models in use / generations)
│   ├── listing_crawler.py  Stage 2  (multiprocessing details, specs, comments, images)
│   └── pipeline.py         sequencing
│
├── dataset/           HuggingFace packaging
│   ├── schema.py      the data dictionary (FieldDoc per column)
│   ├── hf_builder.py  Parquet subsets with field metadata, image shards, features.json
│   └── card.py        the dataset README, feature tables included
│
└── logging_utils/     rich console + file logging, multi-track progress bars

configs/               run configs (how) + categories/mashina.yaml (what)
tests/                 offline tests; fixtures/ are SYNTHETIC payloads
```

---

## 3. The API

mashina.kg is a Next.js app. Its frontend reads public data from
`https://api.mashina.kg/api/mbank-proxy/v1` (the `apiGetPublic` helper in the
bundle; the full route table is the bundle's `API_ROUTES` object). The endpoints in
use:

| Endpoint | Used for |
|---|---|
| `GET /ads/listings?category_id&page&size&sort_by=created_at&order=desc` | discovery; `size` ≤ 100 |
| `GET /ads/count-total` | the site's total, for the run log |
| `GET /ads/{slug}/detail` | the full ad — note the slug, and the path order |
| `GET /ads/slug/{slug}/characteristic` | catalog spec of the ad's modification (404 if none) |
| `GET /ads/{id}/comments?page&size` | public comments |
| `GET /ads/{attribute_id}/options?category_id[&parent_option_id]` | makes (16), models (17), generations (13) |
| `GET /categories`, `/categories/{id}/attributes` | the taxonomy generator only |

**No browser, no cookie.** Unlike lalafo (Cloudflare Turnstile), these answer a plain
GET with JSON. `http_client.py` is therefore ordinary `requests`, with one
`Session` per thread, exponential backoff on network errors / 5xx, and honest
handling of **429**: it waits for `Retry-After` (or backs off progressively) rather
than retrying hot. It records the last status per thread (`last_status`) so callers
can tell a definitive 404 from a give-up.

**robots.txt.** `mashina.kg/robots.txt` disallows `/api/` — the site's *same-origin
proxy* — plus `/users/`, `/price-statistics` and account pages; none of those is
requested. `api.mashina.kg/robots.txt` allows `/` for generic agents. **Both** declare
`Content-Signal: search=yes, ai-train=no, use=reference`, which is why the dataset is
private-only (`config.HubConfig` refuses a public push). The default User-Agent
identifies the crawler as an academic one; put a contact address in it.

Gotchas found during recon, all encoded in `constants.Api`:

* `/ads/slug/{slug}` and `/ads/{id}` answer **405** — the detail is `/ads/{slug}/detail`.
* The default feed order is by `upped_at` (paid bumps), which reshuffles constantly.
  `sort_by=created_at&order=desc` orders ads by creation — **after a block of
  promoted ads that always comes first** (pages 1–5 of passenger cars in 2026-11,
  ~100 % promoted; regular ads from page ~6 on). A promotion that starts or expires
  mid-walk moves an ad between that block and its chronological place.
* The feed injects a promoted ad into each page (101 rows for `size=100`), sometimes
  from another category.
* `size=500` is rejected; 100 is the practical maximum.

---

## 4. Execution flow

```
cli.crawl
  └── Pipeline.run()
        │
        ├── 1. IdCollector.collect()   for each in-scope leaf category:
        │        • page 1 → total, pages
        │        • every page in parallel; keep items of THIS category (drop promos)
        │        • fewer than total? walk again (scope.discovery_passes)
        │        → discovered.jsonl  (ad_id, slug, title, section, deal, is_verified_seller)
        │
        ├── 1b. VehicleCatalogCollector.collect()   for leaves with catalog: true
        │        • makes per category; generations per category (generations: true)
        │        • models only for the makes found at the start of discovered titles
        │        → makes / models / generations.jsonl   (+ state/catalog_fetches)
        │
        └── 2. ListingCrawler.crawl()
                 • todo = discovered − listings − known-removed
                 • batches → spawned process pool; each process: chunks × thread pool
                 • per ad: detail → parse (catalog match) → spec (once per id)
                   → comments (if any) → images (+ size + dHash)
                 • workers return dicts; the PARENT is the single JSONL writer
                 → listings, users, dealers, specs, price_history, comments, images

cli.build → HFDatasetBuilder.build()
                 • JSONL → single-typed columns → Parquet with field metadata
                 • derived counts (ads_count, listing_count) in one pass
                 • images → embedded Image feature, ~500 MB shards
                 • README.md (+ feature tables), features.json, DATASET_GUIDE.md

cli.validate → Validator.run()   (PKs, FKs, image files, classification + report)
```

Users, dealers and price history are **extracted from each listing payload** in
stage 2 (the API embeds them), so there is no separate network stage for them.

---

## 5. Module reference

### 5.1 `constants.py`
Pure data, site-wide only: `Api` (paths, page size, sort, headers, URL builders),
`OptionAttr` (attribute ids of the cascade), `IMAGE_VARIANTS`, `REGION_CODES` +
`region_code()`, `SPEC_LABELS` (Russian spec label → English column + `num`/`text`).

### 5.2 `taxonomy.py`
`Taxonomy.load(path)` reads one YAML:

* `categories` — leaf id → `section`, `deal`, `name`, `name_en`, `slug`,
  `parent_id` and the flags `catalog` / `generations` / `specs`. Any other key is a
  free-form **label** that becomes a listing column.
* `attributes` — slug → `AttributeSpec(column, kind, description, label_ru)`.
  Synonyms share a column (`fuel_type`, `fuel_c` → `fuel`; `condition`,
  `condition_parts` → `condition`); the first non-null value wins.

`sections` and `deals` are *derived* from the file, and `ScopeConfig` is validated
against them — a typo in a run config fails loudly.

### 5.3 `catalog.py`
`make categories` fetches the tree and every leaf's attribute schema and renders the
taxonomy. **Refreshing keeps curation**: an existing file's `attributes` entries are
kept verbatim and only new slugs are appended; the `categories` block is
regenerated (diff it).

### 5.4 `config.py`
Typed configuration; an unknown key is a `TypeError` at load time. Sections:
`scope`, `http`, `detail` (specs / comments on-off), `catalog`, `multiprocessing`,
`images` (`variant`, `inspect`), `storage`, `dataset` (+ `hub`, private-only),
`logging`. `project_root` is found by walking up to `pyproject.toml`.

### 5.5 `http_client.py` — see §3.

### 5.6 `models.py`
Dataclasses; `to_dict()` feeds JSONL/Parquet. `Listing` declares ~70 core fields and
carries an open-ended `attrs` dict that `to_dict` flattens in with `setdefault` — an
attribute can never clobber a core field. That is also why an attribute whose
natural name collides with a core field is mapped elsewhere in the taxonomy
(`price` → `price_attribute`).

### 5.7 `storage.py`
`JsonlTable` is **unchanged** from the house.kg / lalafo engine. `Storage` wires the
ten tables (`TABLES`: name → primary key) plus `discovered` and three state tables
(`catalog_fetches`, `spec_misses`, `detail_misses`). `iter_jsonl` reads a file
without indexing it — what a worker uses to load the catalog cheaply.

### 5.8 `parsers/listing.py` — the core
`ListingParser(taxonomy, catalog).parse(payload, hint)`:

1. `_attributes` flattens the attribute list by **kind**: `bool` / `int` / `float`
   / `text` / `list` (multi-select `{name: […]}` and phones alike) / `mileage`
   (→ `mileage`, `mileage_unit`, `mileage_km`) / `market` (→ `_position`, `_low`,
   `_high`) / `json`. Text values get two quirks repaired: the `"-1"` sentinel
   becomes null, and a stringified option object (`"{name: Кыргызстан, …}"`)
   becomes its label.
2. Columns that feed core fields (make, model, generation, modification, region,
   city, phones, vin, license_plate, video_url) are popped out of `attrs`.
3. `_vehicle` recovers make/model/generation (§7). For catalog leaves, engine volume
   and power are parsed from the modification name when the attributes are absent
   (`parse_modification`; kW → metric hp for EVs).
4. Prices: the `is_original` price + both conversions; credit offer; counters;
   seller card → `User`; dealer object → `Dealer`; `price_history` → `PriceChange`;
   images → `ImageRef`; and for `specs: true` leaves the `spec_key`.

### 5.9 `parsers/vehicle.py`, `parsers/spec.py`, `parsers/comments.py` — §7, §8, and a
deliberately defensive comment parser (the shape was never observed: comments are
rare). It reads common field names, flattens nested replies whatever they are called,
and always keeps the raw object.

### 5.10 `crawler/` — §6, §7, §9.

### 5.11 `dataset/` — §10.

---

## 6. Discovery

The mashina feed has **no cap** — lalafo's single biggest coverage problem (and its
city-partitioning workaround) simply does not exist here. Two things still need care:

* **Moving pages.** Even sorted by `created_at`, an ad posted or removed mid-walk —
  or one whose promotion starts or ends, moving it into or out of the promoted block
  at the front (§3) — shifts page boundaries, so an ad can slip between two pages. `IdCollector` compares
  what it collected with the feed's `total` and walks the category again (up to
  `scope.discovery_passes`), keeping the union. The log prints `found` against
  `total` for every category, so coverage is visible on every run.
* **Promoted inserts.** Rows whose `category_id` is not the walked leaf are dropped;
  duplicates collapse on `ad_id`.

With `--limit N` (`scope.max_listings`) every stream contributes an even share and
only the pages that share needs are fetched — so `make parsing_run LIMIT=200` touches
all 39 categories in under a minute instead of exhausting passenger cars. Those first
pages are the **promoted block**: a `LIMIT` sample is perfect for testing the code and
biased for analysis.

Discovery re-runs on every crawl (≈ 900 page requests for the whole board). Use
`--skip-discovery` to go straight to the detail stage when resuming.

---

## 7. The vehicle catalog

**Why.** A car's detail payload has `make` and `modification` but **no `model` and
no `generation`** — those live only in the title, which the site composes from its
catalog: `«BMW X5 IV (G05/G18) 40i 3.0 AT 4WD»` = make + model + generation + trim.
Trucks, special machinery and motorcycles are the same minus generations, and their
payloads usually lack even `make`. Without the catalog the car dataset would have no
model column at all.

**Stage 1b** (`crawler/vehicle_catalog.py`) downloads, for every in-scope leaf with
`catalog: true`: the makes (1 request), the generations if `generations: true`
(1 request — ~7 200 for cars), and the **models of the makes that actually start a
discovered title** (1 request each). The car catalog lists 304 makes and the
trailers one 340, but the board uses far fewer — the stage costs a few hundred
requests, recorded in `state/catalog_fetches.jsonl` so a re-run is free.

**Matching** (`VehicleCatalog.match`), all on case-/ё-/whitespace-folded strings:

1. make = the payload's `make` attribute (looked up by name) or the **longest catalog
   make the title starts with**;
2. model = the longest model of that make that the rest of the title starts with;
3. generation = the longest generation name starting with «make model» that the
   title starts with. Generations are bucketed by make at load time, so a match
   compares a few dozen strings, not 7 000.

Matches are **whole-word** (`Kia K5` does not match `Kia K51`). A few lead words
sellers prepend («Продажа …», «Срочно …») are skipped before matching — never
removed from the stored title. `catalog_match` = `generation | model | make |
attribute | null`. Recon: 99 % of 300 car titles matched to a generation, the rest
to a model; titles that match nothing get nulls.

Parts leaves have `catalog: false`: their titles are free text («диски», «лобовое
стекло»), so make/model/generation come only from what the seller filled in
(`catalog_match = attribute`).

Catalogs are **per category**: Mercedes-Benz has one option id in the car catalog and
another in the light-commercial one. Every catalog key is therefore
`"<category_id>:<option_id>"`.

---

## 8. Specs

`characteristic` serves the catalog spec of the ad's modification — dimensions,
engine, transmission, mass, consumption, ~45 fields. It belongs to the
**modification**, not the ad, so `parsers/spec.py` defines

```
spec_key = "<category_id>|<title>|<modification>"     spec_id = sha1(spec_key)[:20]
```

and the crawler fetches it **once per spec_id**. Before each batch the parent hands
the workers every known id (fetched, or known to be missing); a worker asks only for
an unseen one and remembers it for the rest of its batch. A definitive 404 goes to
`state/spec_misses.jsonl` and is never asked again; a network give-up is *not*
recorded, so it is retried on the next run. Listings point at specs through
`spec_id` (null when there is none).

Labels → columns via `constants.SPEC_LABELS`; synonyms collapse («Количество
цилиндров» / «Число цилиндров» → `cylinders`); `num` columns parse with `to_float`
(«-» → null); unknown labels become `spec_<transliterated>` text columns; the raw
sections stay in `sections_raw`.

---

## 9. Multiprocessing

The detail stage dominates a run, so:

* **Worker processes** run `_process_chunk`: a chunk of ads through a
  `ThreadPoolExecutor(threads_per_process)`. Concurrency = `processes ×
  threads_per_process` (default 4 × 4 = 16 ads in flight). Image files use uuid4
  names, so processes never collide in the flat image directory.
* The **parent** is the *single writer* to every JSONL table. Workers return plain
  dicts; `_consume` appends them, **the listing row last** — a listing row in the
  table means everything belonging to it is stored.
* Processes are started with **`spawn`**, not `fork`: the parent runs rich's
  progress-bar threads, and forking a threaded process can deadlock. Workers get only
  primitives (paths, flags, the known spec ids), load the taxonomy and the catalog
  themselves, and append to the parent's log file (`attach_file_log`).
* A worker catches every exception per ad (`status: failed`, logged with traceback);
  one bad payload never kills a chunk. Failed ads are simply retried next run; ads
  whose detail is a 404 are recorded in `state/detail_misses.jsonl` and skipped.

`multiprocessing.enabled: false` (or `--no-mp`) runs the same code in-process with
`http.workers` threads — use it for debugging; tracebacks are then direct.

---

## 10. The data dictionary

`dataset/schema.py` holds a `FieldDoc(description, source, pii)` for every core
column of every subset. `field_docs(subset, taxonomy)` adds the attribute columns
(from the taxonomy, with `mileage` / `market` kinds expanded) and the spec columns
(from `SPEC_LABELS`, with units). `describe()` returns an honest generic text for a
column nobody documented — there is no column without one.

`HFDatasetBuilder` uses it three ways:

1. **Parquet field metadata** — `_write_parquet` attaches `description`, `source`
   and `pii` to every Arrow field of every file (image shards included) while keeping
   the HuggingFace schema metadata, so `load_dataset` still restores the `Image`
   feature.
2. **`features.json`** — subset → [{column, type, description, source, pii}].
3. **The card** — one feature table per subset, generated from (2).

Before writing, `_coerce` makes each column single-typed (int+float → float; a scalar
among lists becomes a one-item list; dicts / nested lists / other mixes → JSON or
string). With kinds pinned in the taxonomy this rarely fires — it is the guard for
the slug nobody has mapped yet.

`stream_upload` and the size-planned shard names work exactly as in the lalafo
builder; the push itself is always `private=True`.

---

## 11. Common maintenance tasks

**mashina moved an endpoint / changed a parameter** → `constants.Api`. Nothing else.

**A new attribute appeared** → it already arrives as a normalised column with an
inferred kind. To give it a clean name, a pinned kind and a description, add one
line to `attributes:` in the taxonomy — check first whether it is a synonym of an
existing concept and, if so, map it to the **same** column.

**A new spec label appeared** → it arrives as `spec_<translit>`. Add it to
`SPEC_LABELS` (with `num` or `text`) to give it an English column.

**The category tree changed** →
`make categories FORCE=1` refreshes `configs/categories/mashina.yaml` (curated
attributes kept), then `git diff` it and re-check the flags.

**Adding a field to `listings`** → add it to `Listing`, populate it in
`ListingParser.parse`, describe it in `dataset/schema.py` (a test fails if a core
field is undocumented), and mention it in `docs/mashina_dataset.md`. Old JSONL rows
lack it; the builder's `_align` fills None.

**A new run config** (say, parts only) → copy `configs/cars.yaml`, change `scope`
and give it **its own `storage.root` and `dataset.output_dir`**.

**Catalog matching got worse** → `make validate` prints the match rate per section.
Look at the unmatched titles in `listings.jsonl` (`catalog_match` null): a new lead
word goes in `vehicle.LEAD_WORDS`; a missing model means its make's list was fetched
before the model existed — delete that `models:<cat>:<make>` line from
`state/catalog_fetches.jsonl` and re-run (with `--skip-discovery`).

---

## 12. Failure modes and debugging

| Symptom | Likely cause |
|---|---|
| `probe` fails / every request times out | Network, or the API host moved — check `constants.API_BASE` against the site's bundle. |
| Many `429` in the log, crawl slows down | Too much concurrency for the site today. Lower `processes` / `threads_per_process`, raise `http.delay`. The client already backs off. |
| `detail` 405 | Someone "fixed" the path to `/ads/slug/{slug}` — it must be `/ads/{slug}/detail`. |
| `model` null for many cars | Catalog not fetched (`catalog.enabled: false`?) or stale; see §11. |
| `spec_id` null for a car | The endpoint had no spec for that modification (`state/spec_misses.jsonl`) — normal for some. |
| Duplicate-looking listings | Re-posts are real. Dedupe on the cover image's `dhash` or `(make, model, year, mileage_km, user_id)`. |
| Workers hang at start | Spawn re-imports the package; an import-time error in a worker shows only in the log file. Try `--no-mp` to see it directly. |
| `cannot pickle` | Something non-primitive leaked into a worker's return — return `.to_dict()` only. |
| Arrow schema error at build | A new nested column `_coerce` could not reconcile — pin its `kind` in the taxonomy. |

**Where to look:** `logs/<run>_<timestamp>.log` keeps `DEBUG` from the parent *and*
the workers — every retry, every 404, every give-up, even when the console showed
only `INFO`.
