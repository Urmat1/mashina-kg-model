"""Stage 1b — download the vehicle catalog the parser needs to recover models.

For every in-scope leaf with ``catalog: true`` (see ``parsers/vehicle.py`` for why):

1. **makes** of the category — one request;
2. **generations** of the category, if the leaf has ``generations: true`` — one
   request returns all of them (~7 000 for cars);
3. **models** — one request *per make*, but only for the makes that actually occur
   in the discovered titles.  The car catalog lists 304 makes and the trucks one 340
   trailer brands; fetching only what the board uses keeps this stage to a few
   hundred requests instead of a few thousand.

Every fetch is recorded in ``state/catalog_fetches.jsonl`` (an empty option list
writes no rows, so the rows alone could not tell "fetched, empty" from "never
fetched"), which makes the stage resumable and nearly free on a re-run.  The
tables it fills — ``makes``, ``models``, ``generations`` — are published as
dataset subsets of their own.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from ..constants import Api, OptionAttr
from ..http_client import MashinaClient
from ..logging_utils import ProgressTracker, get_logger
from ..parsers import VehicleCatalog, generation_rows, make_rows, model_rows
from ..storage import Storage
from ..taxonomy import Taxonomy
from ..utils import now_iso

logger = get_logger(__name__)


class VehicleCatalogCollector:
    def __init__(self, client: MashinaClient, storage: Storage, taxonomy: Taxonomy,
                 progress: ProgressTracker, *, workers: int = 6) -> None:
        self.client = client
        self.storage = storage
        self.taxonomy = taxonomy
        self.progress = progress
        self.workers = workers

    def collect(self, categories: list[int]) -> None:
        leaves = [self.taxonomy.leaves[c] for c in categories
                  if c in self.taxonomy.leaves and self.taxonomy.leaves[c].catalog]
        if not leaves:
            logger.info("no in-scope category has a vehicle catalog — skipped")
            return

        # 1 + 2: makes and generations, one request each per category
        for leaf in leaves:
            cid = leaf.category_id
            self._fetch(f"makes:{cid}", OptionAttr.MAKE, {"category_id": cid},
                        lambda opts, c=cid: make_rows(opts, c), self.storage.makes)
            if leaf.generations:
                self._fetch(f"generations:{cid}", OptionAttr.GENERATION, {"category_id": cid},
                            lambda opts, c=cid: generation_rows(opts, c),
                            self.storage.generations)

        # 3: models, only for makes the board actually uses
        needed = self._makes_in_titles({leaf.category_id for leaf in leaves})
        todo = [(cid, make_id) for cid, make_id in sorted(needed)
                if f"models:{cid}:{make_id}" not in self.storage.catalog_fetches]
        if todo:
            self.progress.track("catalog", len(todo), "catalog: models")

            def grab(job: tuple[int, int]) -> None:
                cid, make_id = job
                self._fetch(f"models:{cid}:{make_id}", OptionAttr.MODEL,
                            {"category_id": cid, "parent_option_id": make_id},
                            lambda opts: model_rows(opts, cid, make_id), self.storage.models)
                self.progress.advance("catalog")

            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                list(pool.map(grab, todo))
            self.progress.complete("catalog")

        logger.info("catalog: %d makes, %d models, %d generations (%d model lists fetched now, "
                    "%d makes in use)", len(self.storage.makes), len(self.storage.models),
                    len(self.storage.generations), len(todo), len(needed))

    # -- helpers -----------------------------------------------------------

    def _fetch(self, fetch_key: str, attribute_id: int, params: dict, to_rows, table) -> None:
        if fetch_key in self.storage.catalog_fetches:
            return
        options = self.client.get_json(Api.options_path(attribute_id), params)
        if not isinstance(options, list):
            logger.warning("catalog: %s returned no option list — will retry next run", fetch_key)
            return
        written = table.extend(r.to_dict() for r in to_rows(options))
        self.storage.catalog_fetches.append({
            "fetch": fetch_key, "options": len(options), "written": written, "at": now_iso(),
        })

    def _makes_in_titles(self, categories: set[int]) -> set[tuple[int, int]]:
        """(category, make_id) pairs whose make starts a discovered title."""
        catalog = VehicleCatalog(self.storage.makes.rows(), [], [])
        needed: set[tuple[int, int]] = set()
        for row in self.storage.discovered.rows():
            cid = row.get("category_id")
            if cid not in categories:
                continue
            make = catalog.match_make(cid, row.get("title"))
            if make is not None:
                needed.add((cid, int(make["make_id"])))
        return needed
