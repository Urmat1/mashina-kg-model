# mashina.kg — Bishkek vehicles parser

A Bishkek-only variant of `mashina-kg-parser`. It collects every vehicle for sale
in Bishkek: passenger cars, commercial vehicles and special machinery.

```bash
make setup         # once
make parsing_run   # collect; re-run to pick up new ads
make validate      # check the data
```

Data goes to `data/`, the packaged Parquet dataset to `hf_dataset/`. The city is
enforced twice: the site filters the feed, and every ad is checked again before it
is stored (skipped ads are listed in `data/state/off_city.jsonl`). Re-running adds
new ads; it does not refresh ads that are already stored.

The rest of this file is the original project's README. The engine and tables are
the same, but its scope, configs and numbers describe the whole board.

---

# mashina.kg — Scraper & HuggingFace Dataset Builder

Scrapes [mashina.kg](https://mashina.kg) — Kyrgyzstan's specialised vehicle
marketplace — into clean, relational HuggingFace datasets: listings, sellers,
dealers, technical specs, price history, the vehicle catalog and images. **The
whole board ships in one run — all 39 categories in 7 sections — and every column
carries its own description inside the Parquet files.**

Where lalafo is the noisy street-level board, mashina is the structured one: its
titles come from a make → model → generation catalog, cars carry a technical spec of
their modification, and the site even publishes its own market-price verdict for
each car. This project turns that structure into a research-grade dataset.

| section | categories | what it holds | scale (2026-11) |
|---|---:|---|---:|
| **car** | 1 | passenger cars — make, model, generation, modification, spec | ~54 800 ads |
| **parts** | 8 | spare parts, tyres, rims, accessories, cars for parts, plates | ~29 100 |
| **commercial** | 5 | light commercial, trucks, tractor units, trailers, buses | ~3 000 |
| **services** | 10 | repair, tow trucks, rental, taxi, cargo, washing… | ~1 400 |
| **moto** | 6 | motorcycles, ATVs, scooters, snowmobiles… | ~700 |
| **spec** | 8 | cranes, excavators, loaders, agricultural… | ~700 |
| **buy** | 1 | «Куплю» — wanted ads (buyers, not sellers) | ~400 |
| | **39** | | **90 006** |

* **~650 000 images** (estimated from samples), embedded as a HuggingFace `Image` feature (+ perceptual hash)
* Recovered **model & generation** for 99 % of cars (the API does not serve them)
* **Technical specs** — dimensions, engine, power, consumption — once per modification
* Both prices (KGS + USD), price-edit history, the site's market-price estimate
* Seller reply statistics, dealer showrooms, phones, absolute timestamps
* **Feature descriptions embedded** in every Parquet file + `features.json` + the card
* **Resumable** — a crawl killed at 80 % restarts at 80 %
* Field names in English, values kept in the original language (Russian)

## How it works (and how it differs from lalafo)

mashina.kg is a Next.js site whose data comes from a public JSON API on
`api.mashina.kg`. **There is no Cloudflare challenge**: a plain HTTPS GET returns
JSON. So the lalafo engine's browser warm-up (nodriver + Xvfb + `cf_clearance`) is
gone entirely — `requests` with polite pacing is all it takes. Everything else is
the same engine: strict layering, append-only JSONL for resumability, one file for
every site-specific constant, a taxonomy YAML for every section-specific one.

What is genuinely new here:

1. **The feed is not capped.** Page 900 answers like page 1, so no city
   partitioning is needed — just a stable sort (`created_at`) and a re-walk when a
   category comes up short.
2. **Models are recovered from the vehicle catalog.** A car's detail payload has
   `make` and `modification` but no `model` or `generation`. A small catalog stage
   downloads the make → model → generation option lists, and the parser matches
   the catalog-composed title against them (longest prefix, whole words).
3. **Specs are fetched once per modification**, not once per ad — tens of
   thousands of requests saved.
4. **The data dictionary is embedded.** Every column of every Parquet file carries
   `description` / `source` / `pii` field metadata.

## Documentation

| Document | For whom |
|---|---|
| **[`docs/mashina_dataset.md`](docs/mashina_dataset.md)** | **Anyone using the data.** Every table and relation, real volumes and fill rates, and every pitfall: KGS-only prices, recovered models, mileage units, regions that are countries, specs that belong to the modification, PII. |
| **[`docs/code_guide.md`](docs/code_guide.md)** | **Anyone maintaining the scraper.** Module by module: the API contract, discovery, the catalog matcher, spec de-duplication, multiprocessing, the embedded dictionary, and how to change any of it. |

The dataset guide ships **with the dataset** as `DATASET_GUIDE.md` (declared by the
`guide:` key of the taxonomy).

## Quick start

```bash
make setup                    # venv (uv) + dependencies
make probe                    # API reachable? ads per category right now
make parsing_run LIMIT=200    # a small crawl — an even share from every category
make validate                 # keys, foreign keys, images, coverage report
make make_hf_dataset          # build the Parquet subsets + card + features.json
```

Then the full run (resumable — Ctrl-C and re-run any time):

```bash
make parsing_run
```

Passenger cars only, into their own data root:

```bash
make parsing_run VERTICAL=cars LIMIT=200
make validate    VERTICAL=cars
make make_hf_dataset VERTICAL=cars
```

`make help` lists the run configs it finds in `configs/`.

### What a full run costs

| | without images | with `large` images |
|---|---|---|
| requests | ~90 k details + specs + ~0.5 k catalog | + ~650 k image downloads |
| time (defaults: 4 processes × 4 threads) | ~3 h | ~8–10 h |
| disk | < 1 GB of JSONL | ~80–90 GB (`medium` ≈ 4× less) |

Measured on samples in 2026-11; the board and the network change. Concurrency is
deliberately modest — this is somebody else's production site.

## Requirements

* Python ≥ 3.10
* [`uv`](https://docs.astral.sh/uv/) (installed automatically by `make setup`)
* Disk for the images (see the table above)

No browser, no display, no Xvfb.

## Commands

| Command | What it does |
|---|---|
| `make help` | Colourised command reference |
| `make setup` | Create `venv/` with `uv` (or reuse it) and install dependencies |
| `make probe` | Check the API and print the ad count of every in-scope category |
| `make parsing_run` | Scrape (resumable). `LIMIT=N` for a smaller run |
| `make validate` | Integrity checks + coverage / catalog-match report |
| `make make_hf_dataset` | Build the Parquet subsets, and push (privately) if configured |
| `make categories` | Regenerate / refresh the taxonomy from the live category tree |
| `make login` | `hf auth login` — only needed to push |
| `make test` | Offline test suite (synthetic fixtures, no network) |
| `make lint` | ruff + mypy |
| `make clean` | Remove `data*/`, `hf_dataset*/` and `logs/` |

All of them accept `VERTICAL=<name>` (or `CONFIG=<path>` to be explicit).
`python -m mashina_parser.cli crawl --help` lists the extra flags
(`--no-images`, `--skip-discovery`, `--processes`, `--no-mp`).

## Configuration

```
configs/
├── all.yaml                 run config — the whole board (default)
├── cars.yaml                run config — passenger cars only
└── categories/
    └── mashina.yaml         taxonomy — every leaf category + the attribute map
```

A **run config** holds the scope, HTTP politeness, worker counts, images, storage
and the dataset settings:

```yaml
categories_file: configs/categories/mashina.yaml

scope:
  sections: [car]            # omit to crawl every section of the taxonomy
  deals: [sale]
  max_listings: null         # null = crawl everything

http:
  delay: 0.1                 # pause after every request, per thread
  user_agent: "mashina-kg-parser/1.0 (academic research crawler; …)"

multiprocessing:
  processes: 4
  threads_per_process: 4     # 16 ads in flight

images:
  variant: large             # small | medium | large

storage:
  root: data_cars            # give every run config its own root
```

The **taxonomy** holds the leaf categories and the attribute map:

```yaml
categories:                  # leaf id -> classification + behaviour flags
  1:  {section: car, deal: sale, slug: car, name: "Легковые", catalog: true, generations: true, specs: true}
  31: {section: parts, deal: sale, slug: tires, name: "Шины", parent_id: 7}

attributes:                  # API slug -> column, value kind, description
  fuel_type: {column: fuel, kind: text, label_ru: "Топливо", description: "Fuel: бензин, …"}
  fuel_c:    {column: fuel, kind: text, label_ru: "Топливо", description: "… (commercial spelling)"}
  mileage:   {column: mileage, kind: mileage, label_ru: "Пробег", description: "Odometer reading"}
```

`section` and `deal` are the two classification axes. `kind` pins each attribute's
value type (`int`, `float`, `bool`, `text`, `list`, `mileage`, `market`, `json`) so
the Parquet schema never wobbles, and `description` is what gets embedded in the
dataset. An attribute slug the map does not list is never dropped — it arrives as a
normalised column with a kind inferred from the API's own types.

## Output

```
data/            (storage.root — data_cars/ for the cars config)
  raw/         discovered, listings, users, dealers, specs, price_history,
               comments, makes, models, generations, images   (*.jsonl)
  images/      image files (uuid4 names, webp)
  state/       catalog_fetches, spec_misses, detail_misses   (resume bookkeeping)
hf_dataset/      (dataset.output_dir)
  data/*.parquet      one file per table + sharded images-*.parquet
  README.md           dataset card, with a feature table for every subset
  features.json       the data dictionary, machine-readable
  DATASET_GUIDE.md    docs/mashina_dataset.md
logs/          one log file per run (DEBUG, every retry and give-up)
```

### Loading the dataset

```python
from datasets import load_dataset

ads    = load_dataset("<repo>", "listings", split="train")
specs  = load_dataset("<repo>", "specs",    split="train")
images = load_dataset("<repo>", "images",   split="train")   # decoded PIL images
```

Or straight from the local build, with each column's meaning at hand:

```python
import pyarrow.parquet as pq
schema = pq.read_schema("hf_dataset/data/listings.parquet")
print(schema.field("model").metadata[b"description"].decode())
```

## Terms, ethics and privacy — read this

* **`robots.txt` on both mashina.kg hosts declares
  `Content-Signal: search=yes, ai-train=no, use=reference`.** The site owner
  reserves the right to have its content used for training AI models. This project
  is for teaching and research **analysis**; the dataset is kept **private**, and
  the code refuses a public HuggingFace push (`dataset.hub.private` is enforced).
  Do not train or fine-tune models on it, and do not redistribute it, without the
  site owner's permission.
* **The data contains personal data**: seller names, phone numbers, account ids,
  occasionally VINs and plates. Every such column is flagged `pii` in the data
  dictionary. Handle it per your data-protection obligations; strip it before
  sharing results.
* **Be a polite client.** The defaults are modest (16 ads in flight, a pause after
  every request, 429 / `Retry-After` honoured), the User-Agent identifies the
  crawler, and only the public endpoints the site's own frontend uses are called.
  Paths that `robots.txt` disallows (`/users/`, `/price-statistics`, …) are not
  touched.
* The test fixtures under `tests/fixtures/` are **synthetic** — no real ad, seller
  or phone number is committed to this repository.
