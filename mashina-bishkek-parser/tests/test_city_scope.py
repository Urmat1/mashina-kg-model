"""``scope.city`` narrows discovery to one city, server-side."""

from __future__ import annotations

import pytest

from mashina_parser.config import Config
from mashina_parser.constants import Api
from mashina_parser.crawler import listing_crawler
from mashina_parser.crawler.id_collector import IdCollector, Stream
from mashina_parser.logging_utils import ProgressTracker
from mashina_parser.parsers import ListingParser
from mashina_parser.storage import Storage

from .conftest import ROOT


class FakeClient:
    def __init__(self) -> None:
        self.params: list[dict] = []

    def get_json(self, path, params=None):
        self.params.append(params)
        page = params["page"]
        return {"total": 2, "pages": 2,
                "items": [{"id": page, "category_id": 1, "slug": f"car-{page}"}]}


def _collect(tmp_path, **kwargs) -> tuple[FakeClient, int]:
    client = FakeClient()
    storage = Storage(raw_dir=tmp_path / "raw", images_dir=tmp_path / "images")
    collector = IdCollector(client, storage, ProgressTracker(enabled=False), **kwargs)
    return client, collector.collect([Stream(1, "car", "sale", "Легковые")])


def test_params_without_city_are_unchanged():
    assert Api.listings_params(1, 3) == {
        "category_id": 1, "page": 3, "size": Api.PAGE_SIZE, **Api.SORT}


def test_city_is_sent_with_every_page(tmp_path):
    client, new = _collect(tmp_path, city="Бишкек")
    assert new == 2
    assert {p["page"] for p in client.params} == {1, 2}
    assert all(p["city"] == "Бишкек" for p in client.params)


def test_no_city_by_default(tmp_path):
    client, _ = _collect(tmp_path)
    assert all("city" not in p for p in client.params)


def test_config_is_bishkek_and_refuses_other_cities():
    config = Config.load(ROOT / "configs/bishkek.yaml")
    assert config.scope.city == "Бишкек"
    config.scope.city = "Ош"
    with pytest.raises(ValueError, match="Бишкек only"):
        config.scope.resolve(config.taxonomy)


def _process(monkeypatch, taxonomy, catalog, payload, city) -> dict:
    for attr in payload["attributes"]:
        if attr["slug"] == "city":
            attr["value_text"] = city

    class Client:
        last_status = 200

        def get_json(self, path, params=None):
            return payload if path.endswith("/detail") else None

    monkeypatch.setattr(listing_crawler, "_W", {
        "client": Client(), "parser": ListingParser(taxonomy, catalog), "specs": False,
        "comments": False, "images_enabled": False})
    task = {"ad_id": payload["id"], "slug": "x", "category_id": 1, "is_verified_seller": False}
    return listing_crawler._process_ad(task)


def test_ad_from_another_city_is_not_stored(monkeypatch, taxonomy, catalog, detail_car):
    res = _process(monkeypatch, taxonomy, catalog, detail_car, "Сеул")
    assert (res["status"], res["city"]) == ("off_city", "Сеул")


def test_bishkek_ad_is_kept(monkeypatch, taxonomy, catalog, detail_car):
    res = _process(monkeypatch, taxonomy, catalog, detail_car, "Бишкек")
    assert res["status"] == "ok"
    assert res["listing"]["city"] == "Бишкек"
