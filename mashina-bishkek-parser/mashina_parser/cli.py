"""Command-line entry points (used by the Makefile targets).

    python -m mashina_parser.cli crawl --limit 200
    python -m mashina_parser.cli crawl
    python -m mashina_parser.cli probe        # is the API up? how big is each leaf?
    python -m mashina_parser.cli build
    python -m mashina_parser.cli validate
    python -m mashina_parser.cli categories --out configs/categories/mashina.yaml --force

`--config` is a top-level flag and must precede the subcommand.  It selects the
scope too: each run config names the taxonomy and the sections it crawls.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.table import Table

from .catalog import fetch_schemas, fetch_tree, leaves, render
from .config import Config
from .constants import Api
from .crawler import Pipeline, make_client
from .dataset import HFDatasetBuilder
from .logging_utils import CONSOLE, ProgressTracker, get_logger, setup_logging
from .storage import Storage
from .validate import Validator

logger = get_logger(__name__)

#: Every vehicle for sale in Bishkek.
DEFAULT_CONFIG = "configs/bishkek.yaml"


def _load(args: argparse.Namespace) -> Config:
    config = Config.load(args.config)
    if getattr(args, "limit", None):
        config.scope.max_listings = args.limit
    if getattr(args, "processes", None):
        config.multiprocessing.processes = args.processes
    if getattr(args, "no_images", False):
        config.images.enabled = False
        config.dataset.include_images = False
    if getattr(args, "no_mp", False):
        config.multiprocessing.enabled = False
    if getattr(args, "no_progress", False):
        config.logging.progress = False
    return config


def _storage(config: Config) -> Storage:
    p = config.paths
    return Storage(raw_dir=p.raw, images_dir=p.images, state_dir=p.state)


def cmd_crawl(args: argparse.Namespace) -> int:
    config = _load(args)
    log_file = setup_logging(config.log_dir, config.logging.level, config.logging.color,
                             run_name="crawl")
    logger.info("logging to %s", log_file)
    Pipeline(config).run(skip_discovery=args.skip_discovery)
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    config = _load(args)
    log_file = setup_logging(config.log_dir, config.logging.level, config.logging.color,
                             run_name="dataset")
    logger.info("logging to %s", log_file)
    storage = _storage(config)
    if not len(storage.listings):
        logger.error("no listings found in %s — run the crawler first", config.paths.raw)
        return 1
    with ProgressTracker(enabled=config.logging.progress) as progress:
        HFDatasetBuilder(config, storage, progress).build()
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    config = _load(args)
    setup_logging(config.log_dir, config.logging.level, config.logging.color, run_name="validate")
    return 0 if Validator(_storage(config), config.taxonomy, config.paths.images).run() else 1


def cmd_probe(args: argparse.Namespace) -> int:
    """Smoke test: API reachable? How many ads per in-scope leaf right now?"""
    config = _load(args)
    setup_logging(config.log_dir, config.logging.level, config.logging.color, run_name="probe")
    client = make_client(config)
    site = client.get_json(Api.COUNT_TOTAL)
    if not isinstance(site, dict):
        logger.error("the API did not answer %s — check the network / Api in constants.py",
                     Api.COUNT_TOTAL)
        return 1
    table = Table(title=f"mashina.kg — {site.get('count', 0):,} ads on the site")
    for col in ("id", "section", "deal", "category", "ads", "catalog", "specs"):
        table.add_column(col, justify="right" if col in ("id", "ads") else "left")
    total = 0
    for cid in config.scope_categories:
        leaf = config.taxonomy.leaves[cid]
        data = client.get_json(Api.LISTINGS, Api.listings_params(
            cid, 1, size=1, city=config.scope.city))
        n = int(data.get("total") or 0) if isinstance(data, dict) else 0
        total += n
        table.add_row(str(cid), leaf.section, leaf.deal, leaf.name, f"{n:,}",
                      "✓" if leaf.catalog else "", "✓" if leaf.specs else "")
    table.add_row("", "", "", "[bold]in scope[/]", f"[bold]{total:,}[/]", "", "")
    CONSOLE.print(table)
    return 0


def cmd_categories(args: argparse.Namespace) -> int:
    """Render (or refresh) a taxonomy file from the live category tree."""
    config = _load(args)
    setup_logging(config.log_dir, config.logging.level, config.logging.color,
                  run_name="categories")
    out = Path(args.out)
    if not out.is_absolute():
        out = config.project_root / out
    if out.exists() and not args.force:
        logger.error("%s exists — pass --force to refresh it (curated attributes are kept)", out)
        return 1
    client = make_client(config)
    tree = fetch_tree(client)
    ids = [leaf["id"] for leaf, _ in leaves(tree)]
    logger.info("fetching attribute schemas of %d leaf categories…", len(ids))
    text = render(tree, fetch_schemas(client, ids), existing=out if out.exists() else None)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    logger.info("wrote %s — review section/deal/flags before crawling", out)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mashina",
        description="mashina.kg scraper and dataset builder (scope picked by --config)",
    )
    parser.add_argument("-c", "--config", default=str(Path(DEFAULT_CONFIG)))
    sub = parser.add_subparsers(dest="command", required=True)

    crawl = sub.add_parser("crawl", help="discover ads, fetch catalog, details, specs, images")
    crawl.add_argument("--limit", type=int, help="stop after N listings (spread over all streams)")
    crawl.add_argument("--processes", type=int, help="override worker processes")
    crawl.add_argument("--no-images", action="store_true", help="skip image downloads")
    crawl.add_argument("--no-mp", action="store_true", help="single process (threads only)")
    crawl.add_argument("--no-progress", action="store_true")
    crawl.add_argument("--skip-discovery", action="store_true",
                       help="reuse discovered.jsonl; go straight to catalog + details")
    crawl.set_defaults(func=cmd_crawl)

    build = sub.add_parser("build", help="package the HuggingFace dataset")
    build.add_argument("--no-images", action="store_true", help="tabular subsets only")
    build.add_argument("--no-progress", action="store_true")
    build.set_defaults(func=cmd_build)

    validate = sub.add_parser("validate",
                              help="check keys, foreign keys and images; report coverage")
    validate.set_defaults(func=cmd_validate)

    probe = sub.add_parser("probe", help="check the API and count ads per in-scope category")
    probe.set_defaults(func=cmd_probe)

    cats = sub.add_parser("categories", help="generate / refresh the taxonomy from the live tree")
    cats.add_argument("--out", required=True, help="taxonomy file to write")
    cats.add_argument("--force", action="store_true", help="overwrite (keeps curated attributes)")
    cats.set_defaults(func=cmd_categories)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
