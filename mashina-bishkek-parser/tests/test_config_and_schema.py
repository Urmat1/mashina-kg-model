"""Config contracts, schema coercion and the embedded data dictionary."""

from __future__ import annotations

import pytest

from mashina_parser.config import Config, HubConfig, ImageConfig
from mashina_parser.dataset.hf_builder import _coerce
from mashina_parser.dataset.schema import CORE, describe, field_docs
from mashina_parser.models import Listing
from mashina_parser.utils import column_name, hamming, to_float

from .conftest import ROOT


def test_shipped_configs_load():
    config = Config.load(ROOT / "configs/bishkek.yaml")
    assert config.scope_categories == [1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14, 15]


def test_public_push_is_refused():
    with pytest.raises(ValueError, match="ai-train=no"):
        HubConfig(push=True, repo_id="x/y", private=False)
    HubConfig(push=True, repo_id="x/y", private=True)    # private is fine


def test_bad_image_variant():
    with pytest.raises(ValueError):
        ImageConfig(variant="original")


def test_coerce_makes_columns_single_typed():
    rows = [
        {"a": 1, "b": "x", "c": ["p"], "d": {"k": 1}, "e": True},
        {"a": 2.5, "b": ["y"], "c": None, "d": None, "e": "maybe"},
    ]
    out = _coerce(rows)
    assert [r["a"] for r in out] == [1.0, 2.5]          # int + float -> float
    assert [r["b"] for r in out] == [["x"], ["y"]]      # scalar joins the lists
    assert out[0]["c"] == ["p"]                         # clean list untouched
    assert out[0]["d"] == '{"k": 1}'                    # dict -> JSON
    assert [r["e"] for r in out] == ["True", "maybe"]   # any other mix -> str


def test_every_core_listing_field_is_documented(taxonomy):
    docs = field_docs("listings", taxonomy)
    declared = set(Listing.__dataclass_fields__) - {"attrs", "labels"}
    assert declared <= set(docs), declared - set(docs)
    # attribute columns are documented from the taxonomy, kinds expanded
    for column in ("fuel", "mileage_km", "market_price_position", "options_safety"):
        assert column in docs
    assert docs["phones"].pii is True
    # an unknown column still gets an honest description
    assert "not in the taxonomy" in describe("listings", "zzz_new", docs).description


def test_every_table_has_a_dictionary():
    from mashina_parser.storage import TABLES

    assert set(TABLES) <= set(CORE)


def test_small_utils():
    assert column_name("km, mi") == "km_mi" and column_name("1") == "attr_1"
    assert to_float("55 896 ⃀") == 55896.0 and to_float("-") is None
    assert hamming("ff00", "ff01") == 1
