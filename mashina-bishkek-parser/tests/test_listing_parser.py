"""The detail parser against a saved (synthetic) payload."""

from __future__ import annotations

from mashina_parser.parsers import ListingParser, spec_id_for


def parse(taxonomy, catalog, payload, **hint):
    parsed = ListingParser(taxonomy, catalog).parse(payload, hint=hint)
    assert parsed is not None
    return parsed


def test_identity_classification_and_prices(taxonomy, catalog, detail_car):
    p = parse(taxonomy, catalog, detail_car, is_verified_seller=True)
    ad = p.listing
    assert ad.ad_id == 9000001
    assert ad.url == "https://mashina.kg/details/toyota-camry-0000000000000000000000aa"
    assert (ad.section, ad.deal, ad.category_slug) == ("car", "sale", "car")
    # original currency kept; both conversions present
    assert (ad.price, ad.currency) == (25000.0, "USD")
    assert (ad.price_kgs, ad.price_usd) == (2186250.0, 25000.0)
    assert ad.credit_monthly_payment_kgs == 45000.0
    assert ad.credit_min_down_payment_pct == 20.0
    assert ad.is_verified_seller is True          # from the feed hint, not the detail
    assert ad.created_time is not None and ad.created_at.endswith("+06:00")


def test_model_and_generation_recovered_from_title(taxonomy, catalog, detail_car):
    ad = parse(taxonomy, catalog, detail_car).listing
    assert (ad.make, ad.make_id) == ("Toyota", 10)
    assert (ad.model, ad.model_id) == ("Camry", 100)
    # the restyling is longer, so it wins over plain "XV70"
    assert ad.generation == "Toyota Camry XV70 Рестайлинг"
    assert ad.generation_year_from == 2021
    assert ad.catalog_match == "generation"
    assert ad.modification == "2.5 AT (181 л.с.)"


def test_attribute_kinds(taxonomy, catalog, detail_car):
    row = parse(taxonomy, catalog, detail_car).listing.to_dict()
    assert row["year"] == 2021                              # int from value_text
    assert row["engine_volume_l"] == 2.5                    # float
    assert row["customs_cleared"] is True                   # bool
    assert row["fuel"] == "бензин" and row["transmission"] == "автомат"   # synonyms mapped
    assert row["registration_country"] == "Кыргызстан"      # 'Accounting' renamed
    assert row["options_safety"] == ["подушки безопасности", "камера 360"]  # multicheckbox
    assert row["phones"] == ["996000000001"]                # text phone -> list
    # mileage in miles: kept as entered, converted for comparison
    assert (row["mileage"], row["mileage_unit"]) == (48000.0, "mi")
    assert row["mileage_km"] == 77249.0
    # market estimate expands into three columns
    assert row["market_price_position"] == "below_market"
    assert (row["market_price_low"], row["market_price_high"]) == (26000.0, 30000.0)
    assert row["price_vs_market_pct"] == -8.0
    # an unknown slug is never dropped
    assert row["brand_new_field"] is False
    assert any(a["slug"] == "brand_new_field" for a in row["attributes_raw"])


def test_region_abroad(taxonomy, catalog, detail_car):
    ad = parse(taxonomy, catalog, detail_car).listing
    assert (ad.region, ad.region_code, ad.city) == ("Южная Корея", "abroad", "Сеул")


def test_entities_and_history(taxonomy, catalog, detail_car):
    p = parse(taxonomy, catalog, detail_car)
    assert p.user.user_id == 123456 and p.user.reply_percentage == 90.0
    assert p.user.phones == ["+996000000002"]
    assert p.dealer.dealer_id == 77 and p.dealer.tariff == "drive"
    assert p.dealer.phones == ["+996000000002"]
    assert p.listing.dealer_id == 77
    assert len(p.price_history) == 1
    assert p.price_history[0].price_difference == -1500.0
    assert p.listing.price_change_count == 1
    assert [i.position for i in p.images] == [0, 1]
    assert p.listing.promotions == ["exclusive"]          # inactive "top" dropped
    assert "expires_at" in p.listing.promotions_raw


def test_spec_key_only_for_spec_leaves(taxonomy, catalog, detail_car):
    p = parse(taxonomy, catalog, detail_car)
    assert p.spec_key == "1|Toyota Camry XV70 Рестайлинг 2.5 AT|2.5 AT (181 л.с.)"
    assert p.listing.spec_id == spec_id_for(p.spec_key)

    detail_car["category_id"] = 31            # tyres: no specs, no catalog
    p = parse(taxonomy, catalog, detail_car)
    assert p.spec_key is None and p.listing.spec_id is None
    assert p.listing.section == "parts"
    assert p.listing.catalog_match == "attribute"   # make came from the attribute only
    assert p.listing.model is None


def test_rejects_non_ads(taxonomy, catalog):
    parser = ListingParser(taxonomy, catalog)
    assert parser.parse({"detail": "Not Found"}) is None
    assert parser.parse([]) is None


def test_volume_and_power_from_modification(taxonomy, catalog, detail_car):
    # cars carry no volume / power attribute: they come from the modification name
    detail_car["attributes"] = [a for a in detail_car["attributes"] if a["slug"] != "engine_volume"]
    row = parse(taxonomy, catalog, detail_car).listing.to_dict()
    assert (row["engine_volume_l"], row["horse_power"]) == (2.5, 181)


def test_text_value_quirks_are_repaired(taxonomy, catalog, detail_car):
    for a in detail_car["attributes"]:
        if a["slug"] == "Accounting":
            a["value_text"] = "{name: Кыргызстан, category_ids: [1, 2, 3]}"
    detail_car["attributes"].append({
        "slug": "availibility", "name": "Наличие в Кыргызстане", "data_type": "string",
        "input_type": "select", "value_text": "-1",
    })
    row = parse(taxonomy, catalog, detail_car).listing.to_dict()
    assert row["registration_country"] == "Кыргызстан"
    assert row["availability"] is None


def test_option_object_instead_of_label(taxonomy, catalog, detail_car):
    tail = "category_ids: [1, 2, 3]"
    for a in detail_car["attributes"]:
        if a["slug"] == "Accounting":
            a["value_text"] = None
            a["value_json"] = {"name": f"Не стоит на учёте, {tail}", "category_ids": [1, 2, 3]}
    row = parse(taxonomy, catalog, detail_car).listing.to_dict()
    assert row["registration_country"] == "Не стоит на учёте"
