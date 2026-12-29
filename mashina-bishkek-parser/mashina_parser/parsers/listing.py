"""Parse a listing-detail JSON payload into records.

The detail endpoint returns ~37 top-level fields, an ``attributes`` list, the seller
card (``user_short``), the dealer, and the price history.  This module turns one
such object into:

* a :class:`~mashina_parser.models.Listing` (core fields + flattened attributes),
* image descriptors (downloaded and keyed later by the crawler),
* the seller (→ users), the dealer (→ dealers), price edits (→ price_history),
* the ``spec_key`` of its catalog modification, when the leaf serves specs.

The parser is bound to a :class:`~mashina_parser.taxonomy.Taxonomy`: it is the
taxonomy that says how a leaf classifies, which attribute slugs get which English
column and **which value kind** (so the Parquet schema is stable), and whether
the leaf's titles come from the vehicle catalog.  An attribute slug the taxonomy
does not list is never dropped — it becomes a normalised column with a kind
inferred from the API's own ``data_type`` / ``input_type``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from ..constants import Api, region_code
from ..models import Dealer, Listing, PriceChange, User
from ..taxonomy import Taxonomy
from ..utils import clean_text, column_name, iso_to_epoch, now_iso, to_float, to_int
from .spec import spec_id_for, spec_key
from .vehicle import VehicleCatalog, VehicleMatch, parse_modification

#: Attribute columns that feed a core Listing field instead of staying in `attrs`.
_CORE_FROM_ATTRS = (
    "make", "model", "generation", "modification",
    "region", "city", "phones", "vin", "license_plate", "video_url",
)

_MILES = ("mi", "mile", "миль", "ми")


@dataclass(slots=True)
class ImageRef:
    """An image described by the ad, before it is downloaded."""

    image_id: int | None
    position: int
    source_hash: str | None
    url_small: str | None
    url_medium: str | None
    url_large: str | None

    def url(self, variant: str) -> str | None:
        return {"small": self.url_small, "medium": self.url_medium,
                "large": self.url_large}.get(variant)


@dataclass(slots=True)
class ParsedAd:
    """Everything one detail payload yields."""

    listing: Listing
    images: list[ImageRef] = field(default_factory=list)
    user: User | None = None
    dealer: Dealer | None = None
    price_history: list[PriceChange] = field(default_factory=list)
    #: set when the leaf serves technical specs; the crawler fetches it once per key
    spec_key: str | None = None


class ListingParser:
    """Detail JSON -> records, for one taxonomy (+ the vehicle catalog, if loaded)."""

    def __init__(self, taxonomy: Taxonomy, catalog: VehicleCatalog | None = None) -> None:
        self.taxonomy = taxonomy
        self.catalog = catalog

    def parse(self, payload: Any, hint: dict[str, Any] | None = None) -> ParsedAd | None:
        """``hint`` is the discovered row (carries feed-only fields such as
        ``is_verified_seller``)."""
        if not isinstance(payload, dict) or not payload.get("id"):
            return None
        node, hint = payload, hint or {}

        attrs, raw_attrs = self._attributes(node.get("attributes") or [])
        core = {key: attrs.pop(key, None) for key in _CORE_FROM_ATTRS}

        cat_id = to_int(node.get("category_id"))
        leaf = self.taxonomy.classify(cat_id)
        title = clean_text(node.get("title"))
        vehicle = self._vehicle(leaf, cat_id, title, core)
        if leaf and leaf.catalog and core.get("modification"):
            # cars carry no volume / power attribute; the modification name does
            volume, power = parse_modification(core["modification"])
            if attrs.get("engine_volume_l") is None and volume is not None:
                attrs["engine_volume_l"] = volume
            if attrs.get("horse_power") is None and power is not None:
                attrs["horse_power"] = power

        price, currency, price_kgs, price_usd = self._prices(node)
        analytics = node.get("analytics_params") or {}
        if price_kgs is None:
            price_kgs = to_float(analytics.get("price"))
        if price_usd is None:
            price_usd = to_float(analytics.get("price_usd"))

        credit = node.get("credit_data") or {}
        counters = node.get("counters") or {}
        seller = node.get("user_short") or {}
        dealer_raw = node.get("dealer") if isinstance(node.get("dealer"), dict) else None
        identifiers = node.get("identifiers") or {}
        history = self._price_history(node.get("price_history") or [], int(node["id"]))
        region = clean_text(core["region"])

        listing = Listing(
            ad_id=int(node["id"]),
            slug=node.get("slug"),
            url=Api.ad_url(node["slug"]) if node.get("slug") else None,
            pars_date=now_iso(),
            category_id=cat_id,
            parent_category_id=to_int(node.get("parent_category_id")),
            section=leaf.section if leaf else None,
            deal=leaf.deal if leaf else None,
            category_slug=leaf.slug if leaf else None,
            category_name=leaf.name if leaf else None,
            category_name_en=leaf.name_en if leaf else None,
            labels=dict(leaf.labels) if leaf else {},
            title=title,
            description=clean_text(node.get("description")),
            make=vehicle.make,
            make_id=vehicle.make_id,
            model=vehicle.model,
            model_id=vehicle.model_id,
            generation=vehicle.generation,
            generation_id=vehicle.generation_id,
            generation_year_from=vehicle.year_from,
            generation_year_to=vehicle.year_to,
            modification=clean_text(core["modification"]),
            catalog_match=vehicle.level,
            price=price,
            currency=currency,
            price_kgs=price_kgs,
            price_usd=price_usd,
            price_change_count=len(history),
            credit_monthly_payment_kgs=to_float(credit.get("monthly_payment")),
            credit_min_down_payment_pct=to_float(credit.get("min_down_payment")),
            region=region,
            region_code=region_code(region),
            city=clean_text(core["city"]),
            city_slug=analytics.get("city"),
            user_id=to_int(node.get("user_id")),
            seller_name=clean_text(seller.get("name")),
            seller_type=analytics.get("seller_type"),
            seller_tariff=analytics.get("seller_tariff"),
            is_verified_seller=hint.get("is_verified_seller"),
            is_business_account=seller.get("is_business_account"),
            phones=core["phones"],
            dealer_id=to_int(dealer_raw.get("id")) if dealer_raw else None,
            dealer_slug=dealer_raw.get("slug") if dealer_raw else None,
            views=to_int(counters.get("views_count")),
            favorites=to_int(counters.get("favorites_count")),
            contacts=to_int(counters.get("contacts_count")),
            messages=to_int(counters.get("message_count")),
            complaints=to_int(counters.get("complaint_counter")),
            comments_count=to_int(counters.get("comments_count")),
            status=node.get("status"),
            is_urgent=node.get("is_urgent"),
            is_new=node.get("is_new"),
            has_promotion=node.get("has_promotion"),
            promotions=_promotion_types(node.get("promotions")),
            promotions_raw=_json(node.get("promotions")),
            promo_type=analytics.get("promo_type"),
            paid_stickers=_json(node.get("paid_stickers")),
            moderator_comment=clean_text(_text(node.get("moderator_comment"))),
            vin=clean_text(core["vin"] or identifiers.get("vincode")),
            license_plate=clean_text(core["license_plate"] or identifiers.get("license_plate")),
            video_url=clean_text(node.get("video_url") or core["video_url"]),
            created_at=node.get("created_at"),
            updated_at=node.get("updated_at"),
            upped_at=node.get("upped_at"),
            created_time=iso_to_epoch(node.get("created_at")),
            updated_time=iso_to_epoch(node.get("updated_at")),
            upped_time=iso_to_epoch(node.get("upped_at")),
            attrs=attrs,
            attributes_raw=raw_attrs,
        )

        key = None
        if leaf and leaf.specs:
            key = spec_key(cat_id, title, listing.modification)
            listing.spec_id = spec_id_for(key)  # cleared by the crawler if no spec exists

        images = self._images(node.get("images") or [])
        listing.image_count = len(images)
        return ParsedAd(
            listing=listing,
            images=images,
            user=self._user(node.get("user_id"), seller),
            dealer=self._dealer(dealer_raw),
            price_history=history,
            spec_key=key,
        )

    # -- attributes --------------------------------------------------------

    def _attributes(self, items: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict]]:
        """Flatten the attribute list into (columns, raw list).

        Synonyms map onto one column (``fuel_type`` / ``fuel_c`` -> ``fuel``); the
        first non-null value wins.  ``mileage`` and ``market`` kinds expand into
        several columns.
        """
        attrs: dict[str, Any] = {}
        raw: list[dict[str, Any]] = []
        for a in items:
            slug = a.get("slug")
            if not slug:
                continue
            spec = self.taxonomy.attribute(slug)
            kind = spec.kind if spec else _infer_kind(a)
            column = spec.column if spec else column_name(slug)

            if kind == "mileage":
                values = _mileage(column, a)
            elif kind == "market":
                values = _market(column, a)
            else:
                values = {column: _value(a, kind)}
            for col, value in values.items():
                if attrs.get(col) is None:
                    attrs[col] = value

            raw.append({
                "slug": slug,
                "name": a.get("name"),
                "data_type": a.get("data_type"),
                "input_type": a.get("input_type"),
                "value": _raw_value(a),
            })
        return attrs, raw

    # -- vehicle identity --------------------------------------------------

    def _vehicle(self, leaf, cat_id: int | None, title: str | None,
                 core: dict[str, Any]) -> VehicleMatch:
        make, model, gen = (clean_text(core.get(k)) for k in ("make", "model", "generation"))
        if leaf and leaf.catalog and self.catalog and cat_id is not None:
            m = self.catalog.match(cat_id, title, make_hint=make)
            # a seller-filled attribute is more specific than the title, when present
            if model:
                m.model, m.model_id = model, None if model != m.model else m.model_id
            if gen and not m.generation:
                m.generation = gen
            return m
        out = VehicleMatch(make=make, model=model, generation=gen)
        if make and self.catalog and cat_id is not None:
            row = self.catalog.find_make(cat_id, make)
            out.make_id = int(row["make_id"]) if row else None
        out.level = "attribute" if (make or model or gen) else None
        return out

    # -- pieces ------------------------------------------------------------

    @staticmethod
    def _prices(node: dict[str, Any]):
        prices = [p for p in node.get("prices") or [] if isinstance(p, dict)]
        original = next((p for p in prices if p.get("is_original")), prices[0] if prices else None)
        by_currency = {p.get("currency"): to_float(p.get("amount")) for p in prices}
        if not original:
            return None, None, by_currency.get("KGS"), by_currency.get("USD")
        return (to_float(original.get("amount")), original.get("currency"),
                by_currency.get("KGS"), by_currency.get("USD"))

    @staticmethod
    def _price_history(items: list[dict[str, Any]], ad_id: int) -> list[PriceChange]:
        out = []
        for i, h in enumerate(items):
            if not isinstance(h, dict):
                continue
            ts = iso_to_epoch(h.get("changed_at"))
            out.append(PriceChange(
                change_id=f"{ad_id}:{ts if ts is not None else i}",
                listing_id=ad_id,
                changed_at=h.get("changed_at"),
                changed_time=ts,
                initial_price=to_float(h.get("initial_price")),
                current_price=to_float(h.get("current_price")),
                currency=h.get("currency"),
                price_difference=to_float(h.get("price_difference")),
            ))
        return out

    @staticmethod
    def _images(images: list[dict[str, Any]]) -> list[ImageRef]:
        refs = []
        for i, im in enumerate(images):
            if not isinstance(im, dict):
                continue
            refs.append(ImageRef(
                image_id=to_int(im.get("id")),
                position=i,
                source_hash=im.get("hash"),
                url_small=im.get("thumb"),
                url_medium=im.get("medium"),
                url_large=im.get("big"),
            ))
        return refs

    @staticmethod
    def _user(user_id: Any, card: dict[str, Any]) -> User | None:
        uid = to_int(user_id)
        if uid is None:
            return None
        reply = card.get("reply_info") or {}
        phones = [str(p) for p in card.get("phones") or [] if p]
        if not phones and card.get("default_phone"):
            phones = [str(card["default_phone"])]
        return User(
            user_id=uid,
            name=clean_text(card.get("name")),
            avatar_url=card.get("image_url"),
            is_business_account=card.get("is_business_account"),
            reply_percentage=to_float(reply.get("reply_percentage")),
            reply_time=to_float(reply.get("reply_time")),
            reply_time_unit=reply.get("time_unit"),
            rating=to_float(card.get("rating")),
            reviews_count=to_int(card.get("reviews_count")),
            site_ads_count=to_int(card.get("ads_count")),
            address=clean_text(card.get("address")),
            phones=phones or None,
            registered_at=card.get("created_at"),
            last_seen_at=card.get("last_seen_at"),
            is_online=card.get("is_online"),
        )

    @staticmethod
    def _dealer(d: dict[str, Any] | None) -> Dealer | None:
        if not d or d.get("id") is None:
            return None
        product: dict[str, Any] = d["product"] if isinstance(d.get("product"), dict) else {}
        phones = [str(p.get("number")) for p in d.get("phones") or []
                  if isinstance(p, dict) and p.get("number")]
        return Dealer(
            dealer_id=int(d["id"]),
            slug=d.get("slug"),
            name=clean_text(d.get("name")),
            is_official=d.get("is_official"),
            is_active=d.get("status"),
            profile_completed=d.get("profile_completed"),
            description=clean_text(d.get("description")),
            email=d.get("email"),
            website=d.get("website"),
            address=clean_text(d.get("address")),
            latitude=to_float(d.get("latitude")),
            longitude=to_float(d.get("longitude")),
            phones=phones or None,
            logo_url=d.get("logo_path"),
            banner_url=d.get("banner_path"),
            socials=_json(d.get("socials")),
            work_schedule=_json(d.get("work_schedule")),
            rating=to_float(d.get("rating")),
            reviews_count=to_int(d.get("reviews_count")),
            site_ads_count=to_int(d.get("ads_count")),
            currency_rate=to_float(d.get("currency_rate")),
            tariff=d.get("product_key"),
            tariff_name=product.get("name"),
            is_autoup=d.get("is_autoup"),
            autoup_time=d.get("autoup_time"),
            created_at=d.get("created_at"),
            disabled_at=d.get("disabled_at"),
        )


# ---------------------------------------------------------------------------
# attribute value extraction
# ---------------------------------------------------------------------------


def _infer_kind(a: dict[str, Any]) -> str:
    """Kind for an attribute the taxonomy does not list, from the API's own types."""
    data_type, input_type = a.get("data_type"), a.get("input_type")
    if a.get("slug") == "phone" or input_type in ("multiselect", "multicheckbox"):
        return "list"
    kinds = {"boolean": "bool", "integer": "int", "decimal": "float", "json": "json"}
    return kinds.get(str(data_type), "text")


def _value(a: dict[str, Any], kind: str) -> Any:
    text, number, flag, blob = (a.get("value_text"), a.get("value_number"),
                                a.get("value_boolean"), a.get("value_json"))
    if kind == "bool":
        if flag is not None:
            return bool(flag)
        if isinstance(text, str) and text.lower() in ("true", "false"):
            return text.lower() == "true"
        return None
    if kind == "int":
        return to_int(number if number is not None else text)
    if kind == "float":
        return to_float(number if number is not None else text)
    if kind == "list":
        if isinstance(blob, dict):
            blob = blob.get("name") or blob.get("names") or blob.get("values")
        if isinstance(blob, list):
            items = [clean_text(str(x)) for x in blob if x is not None]
        elif isinstance(blob, str):
            items = [clean_text(blob)]
        elif text is not None:
            items = [clean_text(str(text))]
        else:
            items = []
        return [x for x in items if x] or None
    if kind == "json":
        return _json(blob) if blob is not None else clean_text(_text(text))
    # text
    if text is None and isinstance(blob, dict) and blob.get("name") is not None:
        text = blob["name"]          # an option object instead of its label
    if text is not None:
        return _clean_choice(_text(text))
    if isinstance(blob, list):
        return clean_text(", ".join(str(x) for x in blob)) or None
    if blob is not None:
        return clean_text(_text(blob))
    if number is not None:
        return str(number)
    return None


_STRINGIFIED_OPTION = re.compile(r"^\{\s*'?name'?\s*:\s*'?([^,'}]+)")
_OPTION_TAIL = re.compile(r",?\s*'?category_ids'?\s*:\s*\[.*$", re.S)


def _clean_choice(value: str | None) -> str | None:
    """Repair the quirks of the API's text values.

    * ``"-1"`` is a form sentinel for "not chosen" (seen in availability and
      registration country) -> null;
    * a few ads carry a *serialised option object* instead of its label, in two
      shapes: ``"{name: Кыргызстан, category_ids: [1, 2, …]}"`` and
      ``"Не стоит на учёте, category_ids: [1, 2, …]"`` -> just the label.
    """
    text = clean_text(value)
    if text is None or text == "-1":
        return None
    m = _STRINGIFIED_OPTION.match(text)
    if m:
        text = m.group(1)
    return clean_text(_OPTION_TAIL.sub("", text))


def _mileage(column: str, a: dict[str, Any]) -> dict[str, Any]:
    """``{"value": "77000", "suffix": "km"}`` -> mileage, mileage_unit, mileage_km."""
    blob: dict[str, Any] = a["value_json"] if isinstance(a.get("value_json"), dict) else {}
    text = a.get("value_text") or ""
    number = to_float(blob.get("value"))
    if number is None:
        number = to_float(a.get("value_number") if a.get("value_number") is not None else text)
    suffix = str(blob.get("suffix") or text).lower()
    unit = "mi" if any(m in suffix.split() or suffix.endswith(m) for m in _MILES) else "km"
    km = None if number is None else float(round(number * 1.609344)) if unit == "mi" else number
    return {column: number, f"{column}_unit": unit if number is not None else None,
            f"{column}_km": km}


def _market(column: str, a: dict[str, Any]) -> dict[str, Any]:
    """The site's market-price estimate: position + the band it was judged against."""
    blob: dict[str, Any] = a["value_json"] if isinstance(a.get("value_json"), dict) else {}
    return {
        f"{column}_position": blob.get("position"),
        f"{column}_low": to_float(blob.get("lower_bound")),
        f"{column}_high": to_float(blob.get("upper_bound")),
    }


def _promotion_types(items: Any) -> list[str] | None:
    """The feed says ``{"key": "vip"}``; the detail says ``{"promotion_type": "vip",
    "activated_at", "expires_at", "meta": {...}}`` — accept both."""
    types = []
    for p in items or []:
        if isinstance(p, dict):
            kind = p.get("promotion_type") or p.get("key")
            if kind and p.get("is_active", True) and kind not in types:
                types.append(str(kind))
    return types or None


def _raw_value(a: dict[str, Any]) -> Any:
    for key in ("value_json", "value_text", "value_number", "value_boolean", "value_date"):
        if a.get(key) is not None:
            return a[key]
    return None


def _text(value: Any) -> str | None:
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _json(value: Any) -> str | None:
    if value in (None, "", [], {}):
        return None
    return json.dumps(value, ensure_ascii=False)
