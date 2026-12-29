"""Stage 2 — fetch each discovered ad's detail, spec, comments and images.

This is the bulk of a run (one detail request per listing plus its photos), so it
is where parallelism earns its keep.  The split is deliberate:

* **worker processes** do the network + parsing + image writing + image hashing.
  Each process receives a *chunk* of ads and works through it with its own thread
  pool, so concurrency = ``processes × threads_per_process``.  Image files are
  named with uuid4, so many processes writing into one flat directory never
  collide — no cross-process lock needed.
* the **parent process** is the single writer to the JSONL tables.  Workers return
  plain dicts; the parent appends them.  One writer means no file-lock dance and a
  consistent, resumable on-disk state.

Workers are started with the ``spawn`` method (no fork of a parent that is running
progress-bar threads) and given only primitives: the taxonomy *path*, the raw
directory to load the vehicle catalog from, and the set of spec ids already known.

**Specs are fetched once per modification.**  Before each batch the parent hands
the workers every spec id it already holds (or knows to be missing); a worker
fetches ``characteristic`` only for an unseen id and remembers it for the rest of
its batch.  Duplicates that slip through in parallel are de-duplicated by the
``specs`` table on write.
"""

from __future__ import annotations

import multiprocessing as mp
import os
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from ..config import Config
from ..constants import CITY, Api
from ..http_client import MashinaClient
from ..logging_utils import ProgressTracker, attach_file_log, current_log_file, get_logger
from ..parsers import ListingParser, SpecParser, VehicleCatalog, parse_comments
from ..parsers.listing import ImageRef
from ..storage import ImageStore, Storage
from ..taxonomy import Taxonomy
from ..utils import inspect_image

logger = get_logger(__name__)

#: Comments page size (the endpoint's default is 20).
_COMMENTS_PAGE = 50


# ---------------------------------------------------------------------------
# Worker side (runs in each child process — or in the parent with --no-mp)
# ---------------------------------------------------------------------------

_W: dict[str, Any] = {}


def _init_worker(settings: dict[str, Any]) -> None:
    attach_file_log(settings.get("log_file"))
    # reads only the three small catalog tables — never the big ones
    catalog = VehicleCatalog.from_raw_dir(settings["raw_dir"]) if settings["catalog"] else None
    _W.clear()
    _W.update(settings)
    _W["client"] = MashinaClient(user_agent=settings["user_agent"], timeout=settings["timeout"],
                                 max_retries=settings["max_retries"], delay=settings["delay"])
    _W["parser"] = ListingParser(Taxonomy.load(settings["taxonomy_path"]), catalog or None)
    _W["spec_parser"] = SpecParser()
    _W["images"] = ImageStore(Path(settings["images_dir"]))
    _W["known_specs"] = set(settings["known_specs"])
    _W["missing_specs"] = set(settings["missing_specs"])


def _process_chunk(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    with ThreadPoolExecutor(max_workers=_W["threads"]) as pool:
        return list(pool.map(_process_ad, tasks))


def _process_ad(task: dict[str, Any]) -> dict[str, Any]:
    """Fetch + parse + spec + comments + images for one ad. Returns plain dicts."""
    client: MashinaClient = _W["client"]
    ad_id = task["ad_id"]
    try:
        payload = client.get_json(Api.detail_path(task["slug"]))
        if payload is None:
            gone = client.last_status == 404
            return {"status": "gone" if gone else "failed", "ad_id": ad_id}

        parsed = _W["parser"].parse(payload, hint=task)
        if parsed is None:
            return {"status": "failed", "ad_id": ad_id}
        listing = parsed.listing
        if listing.city != CITY:
            # the feed is already filtered; this catches ads moved or mislabelled
            return {"status": "off_city", "ad_id": ad_id, "city": listing.city}

        spec, spec_miss = None, None
        if parsed.spec_key and _W["specs"]:
            spec, spec_miss = _resolve_spec(client, task["slug"], parsed.spec_key, listing)
        elif parsed.spec_key:
            listing.spec_id = None  # specs disabled for this run

        comments: list[dict] = []
        if _W["comments"] and (listing.comments_count or 0) > 0:
            comments = _fetch_comments(client, ad_id)

        image_rows: list[dict] = []
        if _W["images_enabled"]:
            image_rows = _download_images(client, parsed.images, ad_id)
        listing.foto_ids = [r["foto_id"] for r in image_rows]

        return {
            "status": "ok",
            "ad_id": ad_id,
            "listing": listing.to_dict(),
            "images": image_rows,
            "user": parsed.user.to_dict() if parsed.user else None,
            "dealer": parsed.dealer.to_dict() if parsed.dealer else None,
            "price_history": [p.to_dict() for p in parsed.price_history],
            "spec": spec,
            "spec_miss": spec_miss,
            "comments": comments,
        }
    except Exception as exc:  # one bad ad must never kill a worker's whole chunk
        logger.exception("ad %s failed: %s", ad_id, exc)
        return {"status": "failed", "ad_id": ad_id}


def _resolve_spec(client: MashinaClient, slug: str, key: str,
                  listing) -> tuple[dict | None, str | None]:
    sid = listing.spec_id
    if sid in _W["missing_specs"]:
        listing.spec_id = None
        return None, None
    if sid in _W["known_specs"]:
        return None, None
    payload = client.get_json(Api.characteristic_path(slug))
    spec = _W["spec_parser"].parse(payload, key, listing.category_id) if payload else None
    if spec is not None:
        _W["known_specs"].add(sid)
        return spec.to_dict(), None
    listing.spec_id = None
    if payload is not None or client.last_status == 404:
        _W["missing_specs"].add(sid)
        return None, sid      # definitive: no spec for this modification
    return None, None         # transient failure — try again on the next run


def _fetch_comments(client: MashinaClient, ad_id: int) -> list[dict]:
    rows: list[dict] = []
    page, pages = 1, 1
    while page <= pages:
        data = client.get_json(Api.comments_path(ad_id), {"page": page, "size": _COMMENTS_PAGE})
        if not isinstance(data, dict):
            break
        rows += [c.to_dict() for c in parse_comments(data.get("items") or [], ad_id)]
        pages = int(data.get("pages") or 1)
        page += 1
    return rows


def _download_images(client: MashinaClient, refs: list[ImageRef], ad_id: int) -> list[dict]:
    store: ImageStore = _W["images"]
    variant: str = _W["variant"]
    cap = _W["max_per_listing"]
    rows = []
    for ref in refs[:cap] if cap else refs:
        url = ref.url(variant) or ref.url_large or ref.url_medium or ref.url_small
        if not url:
            continue
        data = client.get_bytes(url)
        if not data:
            continue
        foto_id, path = store.save(data, url)
        width = height = dhash = None
        if _W["inspect"]:
            width, height, dhash = inspect_image(data)
        rows.append({
            "foto_id": foto_id,
            "listing_id": ad_id,
            "ad_id": ad_id,
            "image_id": ref.image_id,
            "position": ref.position,
            "is_main": ref.position == 0,
            "source_hash": ref.source_hash,
            "variant": variant,
            "url": url,
            "url_small": ref.url_small,
            "url_medium": ref.url_medium,
            "url_large": ref.url_large,
            "width": width,
            "height": height,
            "file_size": len(data),
            "dhash": dhash,
            "file_name": path.name,
        })
    return rows


# ---------------------------------------------------------------------------
# Parent side
# ---------------------------------------------------------------------------


class ListingCrawler:
    """Drives the detail stage over the discovered ads."""

    def __init__(self, config: Config, storage: Storage, progress: ProgressTracker) -> None:
        self.config = config
        self.storage = storage
        self.progress = progress

    def crawl(self, max_listings: int | None = None) -> int:
        todo = self._todo(max_listings)
        if not todo:
            logger.info("no new listings to fetch (%d already stored)", len(self.storage.listings))
            return 0
        logger.info("fetching %d listings (%d already stored, %d known removed)",
                    len(todo), len(self.storage.listings), len(self.storage.detail_misses))
        self.progress.track("listings", len(todo), "fetching listings")
        self.progress.track("images", None, "downloading images")
        self.progress.track("specs", None, "technical specs")

        written = 0
        for batch in _chunks(todo, self._batch_size()):
            written += self._consume(self._map(batch))
        self.progress.complete("listings")
        self.progress.complete("images")
        self.progress.complete("specs")
        s = self.storage
        logger.info("detail stage done: %d listings, %d images, %d users, %d dealers, "
                    "%d specs, %d price changes, %d comments",
                    len(s.listings), len(s.images), len(s.users), len(s.dealers),
                    len(s.specs), len(s.price_history), len(s.comments))
        return written

    # -- batches -----------------------------------------------------------

    def _map(self, tasks: list[dict[str, Any]]) -> Iterable[dict[str, Any]]:
        """Run the worker over tasks — as spawned processes, or threads in-process."""
        mpc = self.config.multiprocessing
        settings = self._worker_settings()
        if mpc.enabled and len(tasks) > mpc.chunk_size:
            ctx = mp.get_context("spawn")
            with ctx.Pool(processes=self._processes(), initializer=_init_worker,
                          initargs=(settings,)) as pool:
                for results in pool.imap_unordered(_process_chunk,
                                                   list(_chunks(tasks, mpc.chunk_size))):
                    yield from results
        else:
            _init_worker(settings)
            for chunk in _chunks(tasks, mpc.chunk_size):
                yield from _process_chunk(chunk)

    def _consume(self, results: Iterable[dict[str, Any]]) -> int:
        written = failed = 0
        for res in results:
            self.progress.advance("listings")
            status = res["status"]
            if status == "gone":
                self.storage.detail_misses.append({"ad_id": res["ad_id"]})
                continue
            if status == "off_city":
                self.storage.off_city.append({"ad_id": res["ad_id"], "city": res["city"]})
                continue
            if status != "ok":
                failed += 1
                continue
            self._write(res)
            written += 1
        if failed:
            logger.warning("%d ads failed in this batch — they will be retried on the next run",
                           failed)
        return written

    def _write(self, res: dict[str, Any]) -> None:
        s = self.storage
        for row in res["images"]:
            s.images.append(row)
            self.progress.advance("images")
        if res["user"]:
            s.users.append(res["user"])
        if res["dealer"]:
            s.dealers.append(res["dealer"])
        if res["spec"] and s.specs.append(res["spec"]):
            self.progress.advance("specs")
        if res["spec_miss"]:
            s.spec_misses.append({"spec_id": res["spec_miss"]})
        s.price_history.extend(res["price_history"])
        s.comments.extend(res["comments"])
        s.listings.append(res["listing"])   # last: a listing row means "all of it is stored"

    # -- helpers -----------------------------------------------------------

    def _todo(self, max_listings: int | None) -> list[dict[str, Any]]:
        """Discovered ads not fetched yet.  With a limit, take them round-robin across
        categories, so a small run still covers every category in scope."""
        in_scope = set(self.config.scope_categories)
        by_category: dict[int, list[dict[str, Any]]] = {}
        for row in self.storage.discovered.rows():
            ad_id = row.get("ad_id")
            if (ad_id is None or not row.get("slug") or row.get("category_id") not in in_scope
                    or ad_id in self.storage.listings or ad_id in self.storage.detail_misses
                    or ad_id in self.storage.off_city):
                continue
            by_category.setdefault(row["category_id"], []).append(
                {k: row.get(k) for k in ("ad_id", "slug", "category_id", "is_verified_seller")})
        if not max_listings:
            return [task for tasks in by_category.values() for task in tasks]
        todo: list[dict[str, Any]] = []
        queues = [iter(tasks) for tasks in by_category.values()]
        while queues and len(todo) < max_listings:
            alive = []
            for queue in queues:
                task = next(queue, None)
                if task is not None:
                    todo.append(task)
                    alive.append(queue)
                    if len(todo) >= max_listings:
                        break
            queues = alive
        return todo

    def _processes(self) -> int:
        return self.config.multiprocessing.processes or min(os.cpu_count() or 2, 4)

    def _batch_size(self) -> int:
        """Ads per Pool lifetime.  Between batches the parent refreshes the set of
        known specs it hands to the workers."""
        mpc = self.config.multiprocessing
        return max(500, self._processes() * mpc.chunk_size * 10)

    def _worker_settings(self) -> dict[str, Any]:
        c, p = self.config, self.config.paths
        log_file = current_log_file()
        return {
            "taxonomy_path": str(c.taxonomy_path),
            "raw_dir": str(p.raw),
            "images_dir": str(p.images),
            "state_dir": str(p.state),
            "log_file": str(log_file) if log_file else None,
            "catalog": c.catalog.enabled,
            "user_agent": c.http.user_agent,
            "timeout": c.http.timeout,
            "max_retries": c.http.max_retries,
            "delay": c.http.delay,
            "threads": max(1, c.multiprocessing.threads_per_process
                           if c.multiprocessing.enabled else c.http.workers),
            "specs": c.detail.specs,
            "comments": c.detail.comments,
            "images_enabled": c.images.enabled,
            "variant": c.images.variant,
            "max_per_listing": c.images.max_per_listing,
            "inspect": c.images.inspect,
            "known_specs": sorted(self.storage.specs.keys),
            "missing_specs": sorted(self.storage.spec_misses.keys),
        }


def _chunks(seq: list, size: int) -> Iterator[list]:
    for i in range(0, len(seq), size):
        yield seq[i:i + size]
