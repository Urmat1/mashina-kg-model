"""Build the HuggingFace dataset — one subset (config) per table.

Nine tabular subsets (listings, users, dealers, specs, price_history, comments,
makes, models, generations) plus an embedded image subset.  A subset with no rows
is skipped, so a cars-only run that met no comment simply ships no ``comments``.

**Feature descriptions are embedded.**  Every column of every Parquet file carries
field metadata — ``description``, ``source`` (api / derived / catalog / taxonomy /
crawler) and ``pii`` — from ``dataset/schema.py``.  The same dictionary renders the
card's feature tables and ``features.json``.  A consumer holding only one Parquet
file can still read what each column means.

**Stable schemas.**  Attribute columns are sparse and come from sellers, so before
Arrow sees a table every column is checked for mixed value types: ints and floats
become floats, lists stay lists of strings, anything nested or heterogeneous is
JSON-encoded.  Arrow never has to guess.

Images are embedded as a HF ``Image`` feature in sharded Parquet rather than shipped
as loose files: a repo of hundreds of thousands of small files is painfully slow to
clone and load; embedded-and-sharded lets a consumer do
``load_dataset("<repo>", "images", split="train")`` and get decoded PIL images.

**Streaming upload** (``dataset.stream_upload``) uploads each image shard as soon
as it is written and deletes it, so peak disk is one shard instead of the corpus.
Shard names are identical either way: boundaries are planned up front from the
files' sizes on disk.  The push is **private only** — see ``config.HubConfig``.
"""

from __future__ import annotations

import json
import os
import shutil
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from datasets import Dataset, Features, Image, Value

from ..config import Config
from ..logging_utils import ProgressTracker, get_logger
from ..storage import TABLES, Storage
from .card import build_card
from .schema import describe, field_docs

logger = get_logger(__name__)

#: Tabular subsets, in card order.  ``images`` is appended when enabled.
TABLE_SUBSETS = tuple(name for name in TABLES if name != "images")

#: Columns that are never published (local bookkeeping).
_DROP = {"images": ("file_name",)}

#: Nested columns always JSON-encoded, whatever they hold.
_JSON_COLUMNS = ("attributes_raw",)


class HFDatasetBuilder:
    """Converts the JSONL tables + image files into a HF dataset directory."""

    def __init__(self, config: Config, storage: Storage, progress: ProgressTracker) -> None:
        self.config = config
        self.storage = storage
        self.progress = progress
        self.out_dir = config.dataset_dir
        self.taxonomy = config.taxonomy
        #: subset -> [(column, arrow type)] of what was actually written
        self.schemas: dict[str, list[tuple[str, str]]] = {}

    # -- public API --------------------------------------------------------

    def build(self) -> dict[str, int]:
        if self.out_dir.exists():
            shutil.rmtree(self.out_dir)
        (self.out_dir / "data").mkdir(parents=True, exist_ok=True)

        dataset = self.config.dataset
        self._streaming = dataset.stream_upload and dataset.include_images
        self._api = None
        self._already_uploaded: set[str] = set()
        if self._streaming:
            self._api = self._open_repo()
            self._already_uploaded = self._remote_files(self._api)

        self._counts, self._sections = self._derived_counts()

        counts: dict[str, int] = {}
        for name in TABLE_SUBSETS:
            counts[name] = self._build_table(name)
        if dataset.include_images:
            counts["images"] = self._build_images()

        self._write_card(counts)
        if dataset.hub.push:
            self._push(counts)
        logger.info("[bold green]dataset ready[/] -> %s", self.out_dir)
        return counts

    # -- hub plumbing ------------------------------------------------------

    @property
    def _repo_id(self) -> str:
        repo_id = self.config.dataset.hub.repo_id
        if not repo_id:
            raise ValueError("dataset.hub.push is true but hub.repo_id is not set")
        return repo_id

    def _open_repo(self):
        from huggingface_hub import HfApi

        hub = self.config.dataset.hub
        api = HfApi(token=hub.token)
        api.create_repo(repo_id=self._repo_id, repo_type="dataset", private=True, exist_ok=True)
        return api

    def _remote_files(self, api) -> set[str]:
        try:
            names = {Path(f).name for f in api.list_repo_files(
                repo_id=self._repo_id, repo_type="dataset")}
        except Exception as exc:  # brand-new or unreachable repo — nothing to skip
            logger.debug("could not list repo files (%s) — uploading everything", exc)
            return set()
        shards = {n for n in names if n.startswith("images-") and n.endswith(".parquet")}
        if shards:
            logger.info("repo already holds %d image shard(s) — they will be skipped", len(shards))
        return shards

    # -- derived counts ----------------------------------------------------

    def _derived_counts(self) -> tuple[dict[str, Counter], Counter]:
        c: dict[str, Counter] = {name: Counter() for name in (
            "users", "dealers", "specs", "makes", "models", "generations")}
        sections: Counter = Counter()
        for row in self.storage.listings.rows():
            cat = row.get("category_id")
            sections[row.get("section")] += 1
            if row.get("user_id") is not None:
                c["users"][str(row["user_id"])] += 1
            if row.get("dealer_id") is not None:
                c["dealers"][str(row["dealer_id"])] += 1
            if row.get("spec_id"):
                c["specs"][str(row["spec_id"])] += 1
            if row.get("make_id") is not None:
                c["makes"][f"{cat}:{row['make_id']}"] += 1
            if row.get("model_id") is not None:
                c["models"][f"{cat}:{row['model_id']}"] += 1
            if row.get("generation_id") is not None:
                c["generations"][f"{cat}:{row['generation_id']}"] += 1
        return c, sections

    _COUNT_FIELD = {"users": "ads_count", "dealers": "ads_count", "specs": "listing_count",
                    "makes": "listing_count", "models": "listing_count",
                    "generations": "listing_count"}

    # -- tabular subsets ---------------------------------------------------

    def _build_table(self, name: str) -> int:
        rows = [self._normalise(name, r) for r in self.storage.table(name).rows()]
        if not rows:
            logger.warning("subset %-13s is empty — skipped", name)
            return 0
        rows = _coerce(_align(rows))
        target = self.out_dir / "data" / f"{name}.parquet"
        ds = Dataset.from_list(rows)
        self._write_parquet(ds, target, name)
        size_mb = target.stat().st_size / 1e6
        logger.info("  %-13s %7d rows  %3d cols  %8.2f MB",
                    name, ds.num_rows, len(ds.column_names), size_mb)
        return ds.num_rows

    def _normalise(self, name: str, row: dict[str, Any]) -> dict[str, Any]:
        row = dict(row)
        for col in _DROP.get(name, ()):
            row.pop(col, None)
        for col in _JSON_COLUMNS:
            if col in row and not isinstance(row[col], str):
                row[col] = json.dumps(row[col], ensure_ascii=False) if row[col] else None
        field_name = self._COUNT_FIELD.get(name)
        if field_name:
            key = row.get(TABLES[name])
            row[field_name] = self._counts[name].get(str(key), 0)
        return row

    def _write_parquet(self, ds: Dataset, path: Path, subset: str) -> None:
        """Write with every column's description embedded as Arrow field metadata."""
        table = ds.data.table
        docs = field_docs(subset, self.taxonomy)
        fields = []
        for f in table.schema:
            doc = describe(subset, f.name, docs)
            fields.append(f.with_metadata({
                "description": doc.description,
                "source": doc.source,
                "pii": "true" if doc.pii else "false",
            }))
        schema = pa.schema(fields, metadata=table.schema.metadata)
        pq.write_table(pa.Table.from_arrays(table.columns, schema=schema), path)
        self.schemas.setdefault(subset, [(f.name, str(f.type)) for f in schema])

    # -- image subset ------------------------------------------------------

    _IMAGE_FEATURES = Features({
        "foto_id": Value("string"),
        "listing_id": Value("int64"),
        "ad_id": Value("int64"),
        "image_id": Value("int64"),
        "position": Value("int32"),
        "is_main": Value("bool"),
        "source_hash": Value("string"),
        "variant": Value("string"),
        "url": Value("string"),
        "width": Value("int32"),
        "height": Value("int32"),
        "file_size": Value("int64"),
        "dhash": Value("string"),
        "image": Image(),
    })

    def _build_images(self) -> int:
        rows = list(self.storage.images.rows())
        if not rows:
            logger.warning("no images to package")
            return 0
        image_dir = self.config.paths.images
        with os.scandir(image_dir) as entries:
            sizes = {e.name: e.stat().st_size for e in entries if e.is_file()}
        rows = [r for r in rows if r.get("file_name") in sizes]
        if not rows:
            logger.warning("no image files on disk for the image rows")
            return 0

        plan = self._shard_plan(rows, sizes)
        out_dir, total = self.out_dir / "data", len(plan)
        verb = "packing + uploading images" if self._streaming else "packing images"
        self.progress.track("dataset", len(rows), verb)

        written_mb = 0.0
        for index, chunk in enumerate(plan):
            name = f"images-{index:05d}-of-{total:05d}.parquet"
            if self._streaming and name in self._already_uploaded:
                logger.info("  shard %d/%d already in the repo — skipped", index + 1, total)
                self.progress.advance("dataset", len(chunk))
                continue
            path = out_dir / name
            ds = Dataset.from_list([self._image_record(r, image_dir) for r in chunk],
                                   features=self._IMAGE_FEATURES)
            self._write_parquet(ds, path, "images")
            self.progress.advance("dataset", len(chunk))
            written_mb += path.stat().st_size / 1e6
            if self._streaming:
                self._upload_shard(path, index, total)

        self.progress.complete("dataset")
        held = "uploaded" if self._streaming else "written"
        logger.info("  %-13s %7d rows  %d shard(s)  %8.1f MB %s",
                    "images", len(rows), total, written_mb, held)
        return len(rows)

    def _shard_plan(self, rows: list[dict[str, Any]],
                    sizes: dict[str, int]) -> list[list[dict[str, Any]]]:
        """Split rows into shards by accumulated file bytes, without reading them."""
        limit = _parse_size(self.config.dataset.max_shard_size)
        plan: list[list[dict[str, Any]]] = []
        batch: list[dict[str, Any]] = []
        batch_bytes = 0
        for row in rows:
            batch.append(row)
            batch_bytes += sizes[row["file_name"]]
            if batch_bytes >= limit:
                plan.append(batch)
                batch, batch_bytes = [], 0
        if batch:
            plan.append(batch)
        return plan

    @staticmethod
    def _image_record(row: dict[str, Any], image_dir: Path) -> dict[str, Any]:
        record = {k: row.get(k) for k in HFDatasetBuilder._IMAGE_FEATURES if k != "image"}
        record["image"] = {"path": row["file_name"],
                           "bytes": (image_dir / row["file_name"]).read_bytes()}
        return record

    def _upload_shard(self, path: Path, index: int, total: int) -> None:
        assert self._api is not None
        size_mb = path.stat().st_size / 1e6
        self._api.upload_file(
            path_or_fileobj=str(path), path_in_repo=f"data/{path.name}",
            repo_id=self._repo_id, repo_type="dataset", commit_message=f"Add {path.name}",
        )
        path.unlink()
        logger.info("  shard %d/%d uploaded (%.1f MB) and removed locally",
                    index + 1, total, size_mb)

    # -- card, dictionary & hub --------------------------------------------

    def _write_card(self, counts: dict[str, int]) -> None:
        subsets = [n for n in (*TABLE_SUBSETS, "images") if counts.get(n)]
        dictionary: dict[str, list[dict]] = {}
        for subset in subsets:
            docs = field_docs(subset, self.taxonomy)
            dictionary[subset] = [
                {"column": col, "type": typ, **describe(subset, col, docs).as_dict()}
                for col, typ in self.schemas.get(subset, [])
            ]
        (self.out_dir / "features.json").write_text(
            json.dumps(dictionary, ensure_ascii=False, indent=2), encoding="utf-8")
        card = build_card(counts, subsets, self.config, dictionary, self._sections)
        (self.out_dir / "README.md").write_text(card, encoding="utf-8")
        guide = self.taxonomy.guide
        if guide:
            path = self.config.project_root / guide
            if path.exists():
                shutil.copy(path, self.out_dir / "DATASET_GUIDE.md")
            else:
                logger.warning("taxonomy declares guide %s but it does not exist", path)

    def _push(self, counts: dict[str, int]) -> None:
        """Upload the folder verbatim so the card's ``configs:`` paths stay in sync."""
        api = self._api or self._open_repo()
        total_mb = sum(f.stat().st_size for f in self.out_dir.rglob("*") if f.is_file()) / 1e6
        what = "remaining files" if self._streaming else "dataset"
        logger.info("pushing %s (%.0f MB) to the PRIVATE repo https://huggingface.co/datasets/%s",
                    what, total_mb, self._repo_id)
        api.upload_folder(
            folder_path=str(self.out_dir), repo_id=self._repo_id, repo_type="dataset",
            commit_message=f"mashina.kg dataset ({counts.get('listings', 0)} listings)",
        )
        logger.info("[bold green]pushed[/] -> https://huggingface.co/datasets/%s", self._repo_id)


# ---------------------------------------------------------------------------
# schema helpers
# ---------------------------------------------------------------------------


def _align(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Give every row the same keys (attributes are sparse; Arrow needs one schema)."""
    columns: dict[str, None] = {}
    for row in rows:
        for key in row:
            columns.setdefault(key, None)
    return [{key: row.get(key) for key in columns} for row in rows]


def _coerce(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Make each column single-typed.

    * int + float            -> float
    * list[str] (+ scalars)  -> list[str] (a scalar becomes a one-item list)
    * dict, nested list, or any other mix -> JSON string / plain string
    """
    if not rows:
        return rows
    for col in rows[0]:
        kinds = set()
        nested = False
        for row in rows:
            v = row[col]
            if v is None:
                continue
            if isinstance(v, list):
                kinds.add("list")
                nested = nested or any(not isinstance(x, str) for x in v)
            elif isinstance(v, dict):
                kinds.add("dict")
            elif isinstance(v, bool):
                kinds.add("bool")
            elif isinstance(v, (int, float)):
                kinds.add("float" if isinstance(v, float) else "int")
            else:
                kinds.add("str")
        if len(kinds) <= 1 and not nested and "dict" not in kinds:
            continue
        fix: Callable[[Any], Any]
        if kinds <= {"int", "float"}:
            fix = float
        elif kinds <= {"list", "str"} and not nested:
            fix = _as_list
        elif "dict" in kinds or "list" in kinds:
            fix = _as_json
        else:
            fix = str
        for row in rows:
            if row[col] is not None:
                row[col] = fix(row[col])
    return rows


def _as_list(v: Any) -> list:
    return v if isinstance(v, list) else [v]


def _as_json(v: Any) -> str:
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def _parse_size(text: str) -> int:
    units = {"KB": 10**3, "MB": 10**6, "GB": 10**9, "TB": 10**12}
    value = text.strip().upper()
    for suffix, factor in units.items():
        if value.endswith(suffix):
            return int(float(value[: -len(suffix)]) * factor)
    return int(value)
