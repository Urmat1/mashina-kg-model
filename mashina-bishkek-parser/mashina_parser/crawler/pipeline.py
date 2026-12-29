"""Sequences the crawl stages and reports.

    Pipeline.run()
      ├── 1.  IdCollector.collect()              discover ads per leaf stream
      ├── 1b. VehicleCatalogCollector.collect()  makes / models / generations
      └── 2.  ListingCrawler.crawl()             details + specs + comments + images

There is no stage 0: mashina.kg's API is not behind a challenge, so — unlike the
lalafo engine this one descends from — nothing has to be warmed before crawling.

Users, dealers and price history are extracted from each listing's payload during
stage 2 (the API embeds them), so there is no separate network stage for them;
derived counts are computed at dataset-build time.

Which streams get walked comes from ``config.taxonomy`` + ``config.scope``, so this
class is identical whether the run covers passenger cars only or the whole board.
Each stage is a method, so a subclass can override one without touching the rest.
"""

from __future__ import annotations

from ..config import Config
from ..constants import Api
from ..http_client import MashinaClient
from ..logging_utils import ProgressTracker, get_logger
from ..storage import Storage
from .id_collector import IdCollector, Stream
from .listing_crawler import ListingCrawler
from .vehicle_catalog import VehicleCatalogCollector

logger = get_logger(__name__)


class Pipeline:
    """Owns the client, storage and the crawl stages."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.taxonomy = config.taxonomy
        self.paths = config.paths
        self.storage = Storage(raw_dir=self.paths.raw, images_dir=self.paths.images,
                               state_dir=self.paths.state)
        self.client = make_client(config)

    # -- stages ------------------------------------------------------------

    def streams(self) -> list[Stream]:
        """The in-scope leaf categories, in a stable id order for readable logs."""
        out = []
        for cid in self.config.scope_categories:
            leaf = self.taxonomy.leaves[cid]
            out.append(Stream(cid, leaf.section, leaf.deal, leaf.name, leaf.labels))
        return out

    def discover(self, progress: ProgressTracker) -> None:
        logger.info("[bold]stage 1[/] — discovering ads")
        IdCollector(
            self.client, self.storage, progress,
            page_workers=self.config.http.workers,
            max_pages=self.config.scope.max_pages_per_stream,
            passes=self.config.scope.discovery_passes,
            city=self.config.scope.city,
        ).collect(self.streams(), self.config.scope.max_listings)

    def build_catalog(self, progress: ProgressTracker) -> None:
        if not self.config.catalog.enabled:
            logger.info("[bold]stage 1b[/] — vehicle catalog disabled in config")
            return
        logger.info("[bold]stage 1b[/] — vehicle catalog (makes / models / generations)")
        VehicleCatalogCollector(
            self.client, self.storage, self.taxonomy, progress,
            workers=self.config.http.workers,
        ).collect(self.config.scope_categories)

    def crawl_listings(self, progress: ProgressTracker) -> None:
        logger.info("[bold]stage 2[/] — fetching listing details, specs and images")
        ListingCrawler(self.config, self.storage, progress).crawl(self.config.scope.max_listings)

    # -- orchestration -----------------------------------------------------

    def run(self, *, skip_discovery: bool = False) -> dict[str, int]:
        before = self.storage.summary()
        logger.info("taxonomy [bold]%s[/] (%s) — %d leaf categories in scope: %s",
                    self.taxonomy.vertical, self.taxonomy.source.name, len(self.streams()),
                    ", ".join(self.config.scope.sections or []))
        site = self.client.get_json(Api.COUNT_TOTAL)
        if isinstance(site, dict) and site.get("count") is not None:
            logger.info("the site reports %s ads in total", f"{site['count']:,}")
        logger.info("storage before: %s", before)

        with ProgressTracker(enabled=self.config.logging.progress) as progress:
            if skip_discovery:
                logger.info("[bold]stage 1[/] — skipped (--skip-discovery); %d ads known",
                            len(self.storage.discovered))
            else:
                self.discover(progress)
            self.build_catalog(progress)
            self.crawl_listings(progress)

        after = self.storage.summary()
        logger.info("[bold green]crawl complete[/] — storage: %s", after)
        return after


def make_client(config: Config) -> MashinaClient:
    return MashinaClient(
        user_agent=config.http.user_agent,
        timeout=config.http.timeout,
        max_retries=config.http.max_retries,
        delay=config.http.delay,
    )
