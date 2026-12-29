"""Persistence: append-only JSONL tables + an image store.

Resumability is the whole point.  A full crawl is ~90 000 listings and the better
part of a million images; it *will* be interrupted.  So:

* every record is appended to JSONL the moment it is parsed — nothing is held in
  memory until the end, and a hard kill loses at most the record in flight;
* on start-up each table indexes the keys it already holds and the crawler skips
  them, so a restart resumes instead of re-downloading;
* discovered ids are their own table, so id-discovery and detail-fetching resume
  independently; so is the vehicle catalog.

``JsonlTable`` is unchanged from the house.kg / lalafo engine — it never knew
anything about either site.  Only the set of tables and their keys is mashina's.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from .logging_utils import get_logger

logger = get_logger(__name__)


def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    """Read a JSONL file without indexing it (corrupt lines skipped)."""
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue


class JsonlTable:
    """An append-only JSONL file with a de-duplicating key index. Thread-safe."""

    def __init__(self, path: Path, key: str) -> None:
        self.path = path
        self.key = key
        self._lock = threading.Lock()
        self._keys: set[str] = set()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._load_keys()

    def _load_keys(self) -> None:
        if not self.path.exists():
            return
        recovered = 0
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    logger.warning("skipping corrupt line in %s", self.path.name)
                    continue
                value = row.get(self.key)
                if value is not None:
                    self._keys.add(str(value))
                    recovered += 1
        if recovered:
            logger.info("resuming %s: %d existing rows", self.path.name, recovered)

    # -- reads -------------------------------------------------------------

    def __contains__(self, key: object) -> bool:
        return str(key) in self._keys

    def __len__(self) -> int:
        return len(self._keys)

    @property
    def keys(self) -> set[str]:
        return set(self._keys)

    def rows(self) -> Iterator[dict[str, Any]]:
        return iter_jsonl(self.path)

    # -- writes ------------------------------------------------------------

    def append(self, row: dict[str, Any]) -> bool:
        """Append unless the key is already present. Returns True if written."""
        value = row.get(self.key)
        if value is None:
            raise ValueError(f"row is missing key field {self.key!r}")
        value = str(value)
        with self._lock:
            if value in self._keys:
                return False
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                fh.flush()
            self._keys.add(value)
        return True

    def extend(self, rows: Iterable[dict[str, Any]]) -> int:
        return sum(1 for row in rows if self.append(row))


class ImageStore:
    """Flat directory of images named with uuid4.

    Flat on purpose: the dataset ships images as an embedded HF `Image` feature, so
    directory structure carries no meaning — the FK in the `images` table does.
    uuid4 names also mean many worker processes can write here without a lock.
    """

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    def save(self, data: bytes, url: str) -> tuple[str, Path]:
        extension = ".jpg"
        for candidate in (".webp", ".jpeg", ".png", ".jpg"):
            if url.lower().split("?")[0].endswith(candidate):
                extension = candidate
                break
        foto_id = self.new_id()
        path = self.directory / f"{foto_id}{extension}"
        path.write_bytes(data)
        return foto_id, path

    def __len__(self) -> int:
        return sum(1 for p in self.directory.iterdir() if p.is_file())


#: table name -> primary key.  Order = the order the dataset card lists them in.
TABLES: dict[str, str] = {
    "listings": "ad_id",
    "users": "user_id",
    "dealers": "dealer_id",
    "specs": "spec_id",
    "price_history": "change_id",
    "comments": "comment_id",
    "makes": "make_key",
    "models": "model_key",
    "generations": "generation_key",
    "images": "foto_id",
}


class Storage:
    """Every dataset table + the bookkeeping tables + the image store."""

    def __init__(self, raw_dir: Path, images_dir: Path, state_dir: Path | None = None) -> None:
        state_dir = state_dir or raw_dir.parent / "state"
        #: every ad found in discovery, with its slug and stream classification —
        #: makes discovery resumable and lets detail-fetching run separately
        self.discovered = JsonlTable(raw_dir / "discovered.jsonl", key="ad_id")

        for name, key in TABLES.items():
            setattr(self, name, JsonlTable(raw_dir / f"{name}.jsonl", key=key))

        #: which option lists the catalog stage already fetched ("makes:1", …) —
        #: an empty list writes no rows, so this is what stops a refetch
        self.catalog_fetches = JsonlTable(state_dir / "catalog_fetches.jsonl", key="fetch")
        #: spec keys the API had no spec for (a definitive 404) — never asked again
        self.spec_misses = JsonlTable(state_dir / "spec_misses.jsonl", key="spec_id")
        #: ads whose detail answered 404 (removed between discovery and fetch)
        self.detail_misses = JsonlTable(state_dir / "detail_misses.jsonl", key="ad_id")
        #: ads whose detail names another city — skipped, never stored as listings
        self.off_city = JsonlTable(state_dir / "off_city.jsonl", key="ad_id")
        self.image_store = ImageStore(images_dir)

    # Declared for type checkers; assigned in __init__ from TABLES.
    listings: JsonlTable
    users: JsonlTable
    dealers: JsonlTable
    specs: JsonlTable
    price_history: JsonlTable
    comments: JsonlTable
    makes: JsonlTable
    models: JsonlTable
    generations: JsonlTable
    images: JsonlTable

    def table(self, name: str) -> JsonlTable:
        return getattr(self, name)

    def summary(self) -> dict[str, int]:
        out = {"discovered": len(self.discovered)}
        out.update({name: len(self.table(name)) for name in TABLES})
        return out
