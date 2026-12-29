"""mashina_parser — scraper and HuggingFace dataset builder for mashina.kg.

mashina.kg is a Next.js site whose data comes from a public JSON API
(``api.mashina.kg``) that is **not** behind a bot challenge — so, unlike the lalafo
engine this one descends from, there is no browser warm-up: plain HTTPS is enough.
Everything else follows the house.kg / lalafo philosophy: strict layering,
append-only JSONL for resumability, one file for every site-specific constant.

The engine is **section-agnostic**.  Which part of the board a run crawls comes
from a *taxonomy* YAML under ``configs/categories/`` plus the run config's
``scope``; passenger cars and the whole board are two run configs over one
unchanged pipeline.

Layout
------
    config.py        typed configuration (dataclasses, loaded from configs/*.yaml)
    taxonomy.py      leaf categories, attribute map (column / kind / description)
    catalog.py       renders / refreshes a taxonomy from the live category tree
    constants.py     API contract, image variants, regions, spec labels — the *site*
    http_client.py   requests client: per-thread sessions, retries, 429 backoff
    models.py        dataset records (Listing, User, Dealer, Spec, Image, …)
    storage.py       append-only JSONL tables + image store (resumability)
    parsers/         JSON payload -> records (the only modules that know the schema)
    crawler/         discovery + vehicle catalog + multiprocessing detail fetch
    dataset/         HuggingFace packaging + the embedded data dictionary
    logging_utils/   rich console + file logging, multi-track progress bars
    utils/           transliteration, numbers, timestamps, image hashing
"""

from .config import Config
from .crawler import Pipeline
from .dataset import HFDatasetBuilder
from .storage import Storage
from .taxonomy import AttributeSpec, Leaf, Taxonomy
from .validate import Validator

__version__ = "1.0.0"

__all__ = [
    "AttributeSpec", "Config", "HFDatasetBuilder", "Leaf", "Pipeline", "Storage",
    "Taxonomy", "Validator", "__version__",
]
