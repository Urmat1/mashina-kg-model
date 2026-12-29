"""Stage 1 — discover ads by walking each leaf category's feed.

The mashina feed has **no cap** (unlike lalafo's ~10 k rows per query): page 900 of
the whole board answers like page 1.  So discovery is simple — but two things still
need care:

* **Classification comes from the stream.**  The crawler walks one *leaf* category
  at a time, so the leaf tells us the section and deal; nothing is guessed from text.
  The feed injects promoted ads into every page (a page of 100 holds 101 rows) —
  items whose ``category_id`` is not the leaf's are dropped, duplicates collapse.
* **The feed moves while you page.**  Sorting by ``created_at`` (not the default
  "bumped" order) keeps it nearly still, but ads posted or removed mid-walk still
  shift page boundaries.  A stream that yields fewer ids than its ``total`` is walked
  again (``scope.discovery_passes``) and the union kept.

Discovered rows carry the ``slug`` (the detail endpoint is addressed by slug), the
title (the catalog stage reads makes from it) and ``is_verified_seller`` — the one
useful field the feed has and the detail does not.  They go to their own
``discovered`` table, so this stage is resumable and the heavier detail stage can
run separately.
"""

from __future__ import annotations

import math
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from ..constants import Api
from ..http_client import MashinaClient
from ..logging_utils import ProgressTracker, get_logger
from ..storage import Storage
from ..utils import now_iso

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Stream:
    """One leaf-category crawl stream, as the taxonomy defines it."""

    category_id: int
    section: str
    deal: str
    name: str
    #: extra classification the leaf carries.  Excluded from eq/hash so ``Stream``
    #: stays hashable with a dict field.
    labels: dict[str, Any] = field(default_factory=dict, compare=False)


class IdCollector:
    """Walks the feed of every in-scope stream and records the ads found."""

    def __init__(self, client: MashinaClient, storage: Storage, progress: ProgressTracker,
                 *, page_workers: int = 6, max_pages: int | None = None,
                 passes: int = 2, city: str | None = None) -> None:
        self.client = client
        self.storage = storage
        self.progress = progress
        self.page_workers = page_workers
        self.max_pages = max_pages
        self.passes = passes
        self.city = city

    def collect(self, streams: list[Stream], max_listings: int | None = None) -> int:
        """Discover ads for every stream; returns how many *new* ads were stored.

        With ``max_listings`` each stream contributes an even share and only the
        pages that share needs are fetched, so a small test run touches every
        section instead of exhausting the first one.
        """
        quota = math.ceil(max_listings / len(streams)) if max_listings and streams else None
        self.progress.track("ids", len(streams), "discovering ads")
        new_total = 0
        for stream in streams:
            new_total += self._collect_stream(stream, quota)
            self.progress.advance("ids")
        self.progress.complete("ids")
        logger.info("discovery done: %d ads known (%d new this run)",
                    len(self.storage.discovered), new_total)
        return new_total

    # -- one stream --------------------------------------------------------

    def _collect_stream(self, stream: Stream, quota: int | None) -> int:
        first = self.client.get_json(Api.LISTINGS, Api.listings_params(
            stream.category_id, 1, city=self.city))
        if not isinstance(first, dict):
            logger.warning("stream %s (%d): no feed", stream.name, stream.category_id)
            return 0
        total = int(first.get("total") or 0)
        if self.city and not total:
            logger.warning("  %s: no ads for city %r — check the spelling in scope.city",
                           stream.name, self.city)
        pages = int(first.get("pages") or 0)
        if self.max_pages:
            pages = min(pages, self.max_pages)
        if quota:
            pages = min(pages, math.ceil(quota / Api.PAGE_SIZE))
        expected = min(total, quota) if quota else total

        found: dict[int, dict[str, Any]] = {}
        self._take(first, stream, found)
        for attempt in range(1, self.passes + 1):
            self._walk(stream, range(1 if attempt > 1 else 2, pages + 1), found)
            if len(found) >= expected or quota:
                break
            logger.info("  %s: %d of %d after pass %d — walking again",
                        stream.name, len(found), total, attempt)

        rows = list(found.values())[:quota] if quota else list(found.values())
        new = sum(1 for row in rows if self.storage.discovered.append(row))
        coverage = "(limited)" if quota else _share(len(found), total)
        logger.info("  %-28s total=%-6d found=%-6d %s new=%d",
                    stream.name, total, len(found), coverage, new)
        return new

    def _walk(self, stream: Stream, pages: range, found: dict[int, dict[str, Any]]) -> None:
        lock = threading.Lock()

        def grab(page: int) -> None:
            data = self.client.get_json(Api.LISTINGS, Api.listings_params(
                stream.category_id, page, city=self.city))
            if isinstance(data, dict):
                with lock:
                    self._take(data, stream, found)

        with ThreadPoolExecutor(max_workers=self.page_workers) as pool:
            list(pool.map(grab, pages))

    @staticmethod
    def _take(data: dict[str, Any], stream: Stream, found: dict[int, dict[str, Any]]) -> None:
        stamp = now_iso()
        for item in data.get("items") or []:
            if item.get("category_id") != stream.category_id or not item.get("id"):
                continue  # a promoted ad from another category
            ad_id = int(item["id"])
            if ad_id in found:
                continue
            user = item.get("user") or {}
            found[ad_id] = {
                "ad_id": ad_id,
                "slug": item.get("slug"),
                "category_id": stream.category_id,
                "section": stream.section,
                "deal": stream.deal,
                "title": item.get("title"),
                "is_verified_seller": user.get("is_verified_seller"),
                "discovered_at": stamp,
                **stream.labels,
            }


def _share(found: int, total: int) -> str:
    return f"{found / total:6.1%}" if total else "   n/a"
