"""Shared fixtures: the shipped taxonomy, a tiny vehicle catalog, saved payloads.

Everything here is offline.  The JSON payloads under ``fixtures/`` have the exact
shape of mashina.kg's API responses but **synthetic content** — no real seller,
phone number or ad — so they are safe to commit and to show in class.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mashina_parser.parsers import VehicleCatalog
from mashina_parser.taxonomy import Taxonomy

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def taxonomy() -> Taxonomy:
    return Taxonomy.load(ROOT / "configs/categories/mashina.yaml")


@pytest.fixture(scope="session")
def catalog() -> VehicleCatalog:
    makes = [
        {"category_id": 1, "make_id": 10, "name": "Toyota"},
        {"category_id": 1, "make_id": 11, "name": "Kia"},
        {"category_id": 1, "make_id": 12, "name": "Mercedes-Benz"},
        {"category_id": 5, "make_id": 50, "name": "КамАЗ"},
    ]
    models = [
        {"category_id": 1, "make_id": 10, "model_id": 100, "name": "Camry"},
        {"category_id": 1, "make_id": 10, "model_id": 101, "name": "Land Cruiser"},
        {"category_id": 1, "make_id": 10, "model_id": 102, "name": "Land Cruiser Prado"},
        {"category_id": 1, "make_id": 11, "model_id": 110, "name": "K5"},
        {"category_id": 1, "make_id": 12, "model_id": 120, "name": "G-Класс"},
        {"category_id": 1, "make_id": 12, "model_id": 121, "name": "G-Класс AMG"},
        {"category_id": 5, "make_id": 50, "model_id": 500, "name": "65115"},
    ]
    generations = [
        {"category_id": 1, "generation_id": 1000, "name": "Toyota Camry XV70",
         "year_from": 2017, "year_to": 2021},
        {"category_id": 1, "generation_id": 1001, "name": "Toyota Camry XV70 Рестайлинг",
         "year_from": 2021, "year_to": None},
        {"category_id": 1, "generation_id": 1210, "name": "Mercedes-Benz G-Класс AMG II (W463)",
         "year_from": 2018, "year_to": None},
    ]
    return VehicleCatalog(makes, models, generations)


@pytest.fixture()
def detail_car() -> dict:
    return json.loads((FIXTURES / "detail_car.json").read_text(encoding="utf-8"))


@pytest.fixture()
def characteristic_car() -> dict:
    return json.loads((FIXTURES / "characteristic_car.json").read_text(encoding="utf-8"))
