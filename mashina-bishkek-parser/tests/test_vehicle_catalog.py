"""Longest-prefix, whole-word matching of titles against the catalog."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(("title", "make", "model", "level"), [
    ("Toyota Land Cruiser Prado 150 2.7 AT", "Toyota", "Land Cruiser Prado", "model"),
    ("Toyota Land Cruiser 200 4.5d AT", "Toyota", "Land Cruiser", "model"),
    ("Mercedes-Benz G-Класс AMG II (W463) 63 AMG 4.0 AT", "Mercedes-Benz", "G-Класс AMG",
     "generation"),
    ("Kia K5 2.0 AT", "Kia", "K5", "model"),
    ("Kia K51 2.0 AT", "Kia", None, "make"),          # whole words: K51 is not K5
    ("toyota camry xv70 2.5 at", "Toyota", "Camry", "generation"),   # case-insensitive
    ("Продажа Toyota Camry XV70 2.5 AT", "Toyota", "Camry", "generation"),  # lead word
    ("Lada Granta 1.6 MT", None, None, None),         # make not in this catalog
])
def test_match(catalog, title, make, model, level):
    m = catalog.match(1, title)
    assert (m.make, m.model, m.level) == (make, model, level)


def test_generation_prefers_longest(catalog):
    assert catalog.match(1, "Toyota Camry XV70 2.5 AT").generation == "Toyota Camry XV70"
    m = catalog.match(1, "Toyota Camry XV70 Рестайлинг 2.5 AT")
    assert (m.generation, m.year_from, m.year_to) == ("Toyota Camry XV70 Рестайлинг", 2021, None)


def test_catalogs_are_per_category(catalog):
    assert catalog.match(5, "КамАЗ 65115 самосвал").model == "65115"
    assert catalog.match(1, "КамАЗ 65115").make is None


def test_make_hint_from_attribute(catalog):
    # the attribute names a make; the title still supplies the model
    m = catalog.match(1, "Toyota Camry XV70 2.5 AT", make_hint="Toyota")
    assert (m.make_id, m.model_id) == (10, 100)
    # a make the catalog does not know is kept, flagged as attribute-sourced
    m = catalog.match(1, "Something Else", make_hint="Haval")
    assert (m.make, m.level) == ("Haval", "attribute")


@pytest.mark.parametrize(("text", "expected"), [
    ("40i 3.0 AT (340 л.с.) 4WD", (3.0, 340)),
    ("2.2d AT (200 л.с.) 4WD", (2.2, 200)),
    ("1.5hyb AT (245 л.с.)", (1.5, 245)),
    ("Electro AT (210 кВт)", (None, 286)),          # kW -> metric hp
    ("45.12 kWh Electro AT (70 кВт)", (None, 95)),  # a battery size is not a volume
    (None, (None, None)),
])
def test_parse_modification(text, expected):
    from mashina_parser.parsers import parse_modification

    assert parse_modification(text) == expected
