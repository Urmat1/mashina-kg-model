"""Integrity checks the dataset promises — plus a coverage report.

Each *check* asserts an invariant a consumer relies on; a failure is a real bug (a
broken foreign key, an image row with no file), not a style nit.  The *report* is
informational: how much of what was discovered got fetched, and how well the
vehicle catalog recovered models — numbers worth knowing, not pass/fail.

Run after a crawl, before building.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from .logging_utils import get_logger
from .storage import Storage
from .taxonomy import Taxonomy

logger = get_logger(__name__)


class Validator:
    """Checks the tables against the taxonomy they were crawled for."""

    def __init__(self, storage: Storage, taxonomy: Taxonomy, images_dir: Path) -> None:
        self.storage = storage
        self.taxonomy = taxonomy
        self.images_dir = images_dir
        self.failures: list[str] = []

    def run(self) -> bool:
        self._primary_keys()
        self._foreign_keys()
        self._images()
        self._classification()
        self._prices()
        self.report()

        if self.failures:
            logger.error("[bold red]validation failed[/] — %d problem(s):", len(self.failures))
            for f in self.failures:
                logger.error("  ✗ %s", f)
            return False
        logger.info("[bold green]validation passed[/]")
        return True

    def _fail(self, msg: str) -> None:
        self.failures.append(msg)

    # -- checks ------------------------------------------------------------

    def _primary_keys(self) -> None:
        from .storage import TABLES

        for name, key in TABLES.items():
            seen: set[str] = set()
            dup = nulls = 0
            for row in self.storage.table(name).rows():
                value = row.get(key)
                if value is None:
                    nulls += 1
                elif str(value) in seen:
                    dup += 1
                else:
                    seen.add(str(value))
            if dup:
                self._fail(f"{name}: {dup} duplicate {key}")
            if nulls:
                self._fail(f"{name}: {nulls} rows with a null {key}")

    def _foreign_keys(self) -> None:
        s = self.storage
        users, dealers, specs = s.users.keys, s.dealers.keys, s.specs.keys
        listings = s.listings.keys
        miss: Counter[str] = Counter()
        for row in s.listings.rows():
            if row.get("user_id") is not None and str(row["user_id"]) not in users:
                miss["listings.user_id -> users"] += 1
            if row.get("dealer_id") is not None and str(row["dealer_id"]) not in dealers:
                miss["listings.dealer_id -> dealers"] += 1
            if row.get("spec_id") and str(row["spec_id"]) not in specs:
                miss["listings.spec_id -> specs"] += 1
        for name in ("images", "price_history", "comments"):
            for row in s.table(name).rows():
                if str(row.get("listing_id")) not in listings:
                    miss[f"{name}.listing_id -> listings"] += 1
        makes = {(r.get("category_id"), r.get("make_id")) for r in s.makes.rows()}
        for row in s.models.rows():
            if (row.get("category_id"), row.get("make_id")) not in makes:
                miss["models.make_id -> makes"] += 1
        for what, n in miss.items():
            self._fail(f"{n} rows break {what}")

    def _images(self) -> None:
        if not self.images_dir.exists():
            return
        on_disk = {p.name for p in self.images_dir.iterdir() if p.is_file()}
        missing = sum(1 for row in self.storage.images.rows()
                      if row.get("file_name") not in on_disk)
        if missing:
            self._fail(f"{missing} image rows have no file in {self.images_dir}")

    def _classification(self) -> None:
        sections, deals = set(self.taxonomy.sections), set(self.taxonomy.deals)
        bad = sum(1 for row in self.storage.listings.rows()
                  if row.get("section") not in sections or row.get("deal") not in deals)
        if bad:
            self._fail(f"{bad} listings have a section/deal outside {self.taxonomy.source.name}")

    def _prices(self) -> None:
        bad = sum(1 for row in self.storage.listings.rows()
                  if row.get("price") is not None and not row.get("currency"))
        if bad:
            self._fail(f"{bad} listings have a price but no currency")

    # -- report ------------------------------------------------------------

    def report(self) -> None:
        s = self.storage
        logger.info("[bold]coverage[/]  discovered=%d  fetched=%d  removed-before-fetch=%d",
                    len(s.discovered), len(s.listings), len(s.detail_misses))

        per_section: Counter = Counter()
        match: dict[str, Counter] = defaultdict(Counter)
        no_price = 0
        for row in s.listings.rows():
            section = row.get("section") or "?"
            per_section[section] += 1
            leaf = self.taxonomy.classify(row.get("category_id"))
            if leaf and leaf.catalog:
                match[section][row.get("catalog_match") or "none"] += 1
            if row.get("price_kgs") is None:
                no_price += 1
        for section, n in per_section.most_common():
            logger.info("  %-11s %7d listings", section, n)
        for section, levels in match.items():
            total = sum(levels.values())
            parts = ", ".join(f"{k} {v / total:.1%}" for k, v in levels.most_common())
            logger.info("  catalog match (%s): %s", section, parts)
        if per_section:
            logger.info("  listings without a KGS price: %d (%.1f%%)", no_price,
                        100 * no_price / sum(per_section.values()))
        with_spec = sum(1 for row in s.listings.rows() if row.get("spec_id"))
        logger.info("  specs: %d distinct, %d listings point at one; %d images",
                    len(s.specs), with_spec, len(s.images))
