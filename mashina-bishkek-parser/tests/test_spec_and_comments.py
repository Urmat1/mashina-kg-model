"""Technical-spec flattening and the defensive comment parser."""

from __future__ import annotations

import json

from mashina_parser.parsers import SpecParser, parse_comments, spec_id_for


def test_spec_columns(characteristic_car):
    spec = SpecParser().parse(characteristic_car, "1|t|m", 1)
    v = spec.values
    assert spec.spec_id == spec_id_for("1|t|m")
    assert v["body_type"] == "Седан" and v["seats"] == "5"          # text kinds stay text
    assert (v["length_mm"], v["wheelbase_mm"]) == (4885.0, 2825.0)  # num kinds parse
    assert v["engine_displacement_cc"] == 2487.0 and v["engine_power_hp"] == 181.0
    assert v["cylinders"] == 4.0
    assert v["fuel_city_l_100km"] is None           # "-" on the site -> null
    assert v["fuel_mixed_l_100km"] == 7.3           # NBSP in the label still maps
    assert v["spec_sovsem_novyy_parametr"] == "да"  # unknown label: kept, transliterated
    assert json.loads(spec.sections_raw)["sections"][0]["title"] == "Кузов"
    assert spec.image_urls == ["https://example.invalid/series_1200x900serie.jpg"]


def test_spec_empty_payload():
    assert SpecParser().parse({"sections": []}, "k", 1) is None
    assert SpecParser().parse(None, "k", 1) is None


def test_comments_nested_and_unknown_shape():
    items = [
        {"id": 5, "text": "Ещё продаёте?", "user": {"name": "A"}, "created_at": "2026-11-01",
         "replies": [{"id": 6, "content": "Да", "author_name": "B"}]},
        {"message": "без id"},
    ]
    rows = parse_comments(items, listing_id=42)
    assert [(c.comment_id, c.parent_id, c.text, c.author_name) for c in rows] == [
        ("5", None, "Ещё продаёте?", "A"),
        ("6", "5", "Да", "B"),
        ("42:2", None, "без id", None),
    ]
    assert "replies" not in json.loads(rows[0].raw)   # children are rows of their own
