"""The data dictionary: one description for every column of every subset.

This is the single source of truth the dataset builder **embeds** in the output:

* as Parquet **field metadata** (``description``, ``source``, ``pii``) on every column
  of every file — so ``pyarrow.parquet.read_schema(f).field("price").metadata``
  explains the column without any other document at hand;
* as the **feature tables** in the dataset card (README.md);
* as ``features.json`` — the machine-readable dictionary, for tooling and students.

Core fields are described here.  Attribute columns are described by the taxonomy
YAML (they vary by section), technical-spec columns by ``constants.SPEC_LABELS``.
A column nobody described still gets an honest generic description — never none.
"""

# ruff: noqa: E501 — the description tables are data; one row per line reads best
from __future__ import annotations

from dataclasses import asdict, dataclass

from ..constants import SPEC_LABELS
from ..taxonomy import Taxonomy


@dataclass(frozen=True, slots=True)
class FieldDoc:
    description: str
    #: where the value comes from: api | derived | catalog | taxonomy | crawler
    source: str = "api"
    #: personal data (contact numbers, names, account ids) — handle accordingly
    pii: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


def _d(description: str, source: str = "api", pii: bool = False) -> FieldDoc:
    return FieldDoc(description, source, pii)


LISTINGS: dict[str, FieldDoc] = {
    # identity
    "ad_id": _d("PK. mashina.kg's listing id; stable across crawls, so snapshots can be joined."),
    "slug": _d("URL slug of the ad (make-model-<hex>); the detail endpoint is addressed by it."),
    "url": _d("Public ad page: https://mashina.kg/details/<slug>.", "derived"),
    "pars_date": _d("When this row was scraped (ISO-8601, UTC).", "crawler"),
    # classification
    "category_id": _d("Leaf category id (1 = passenger cars, 30 = spare parts, …)."),
    "parent_category_id": _d("Parent category id (16 commercial, 17 spec, 18 moto, 7 parts, 28 services)."),
    "section": _d("Top-level section of the board: car, commercial, spec, moto, parts, services, buy.", "taxonomy"),
    "deal": _d("Kind of ad: sale (an offer to sell), service (a service offered), buy (a wanted ad).", "taxonomy"),
    "category_slug": _d("Leaf category slug (car, trucks, tires, repair, …).", "taxonomy"),
    "category_name": _d("Leaf category name in Russian, as on the site.", "taxonomy"),
    "category_name_en": _d("Leaf category name in English, as the API provides it.", "taxonomy"),
    # content
    "title": _d("Ad title. For vehicles the site composes it from the catalog: «Make Model Generation Trim»."),
    "description": _d("Free-text description written by the seller (Russian/Kyrgyz)."),
    # vehicle
    "make": _d("Manufacturer — from the `make` attribute when present, else matched from the title against the category's catalog.", "catalog"),
    "make_id": _d("FK -> makes.make_id (catalog option id), when the make was matched in the catalog.", "catalog"),
    "model": _d("Model. Not in the API's attributes for cars: recovered by longest-prefix match of the title against the make's model list (see catalog_match).", "catalog"),
    "model_id": _d("FK -> models.model_id (catalog option id), when matched.", "catalog"),
    "generation": _d("Generation, as the catalog's full name «Make Model Generation» (e.g. «BMW X5 IV (G05/G18)»). Cars and motorcycles only.", "catalog"),
    "generation_id": _d("FK -> generations.generation_id, when matched.", "catalog"),
    "generation_year_from": _d("First production year of the matched generation (catalog).", "catalog"),
    "generation_year_to": _d("Last production year of the matched generation; null = still in production.", "catalog"),
    "modification": _d("Engine/trim as the catalog names it, e.g. «2.5 AT (181 л.с.)» (attribute `modification`)."),
    "catalog_match": _d("How make/model/generation were obtained: generation | model | make (deepest catalog level matched from the title), attribute (copied from seller-filled attributes), or null.", "derived"),
    # price
    "price": _d("Asking price in `currency` (the API's `is_original` price)."),
    "currency": _d("Currency of `price`. KGS on every ad sampled in 2026-11: the site stores prices in som."),
    "price_kgs": _d("Price in Kyrgyz som — the comparable price column."),
    "price_usd": _d("Price in US dollars as the site converts it, at one site-wide rate (≈87.45 KGS/USD in 2026-11)."),
    "price_change_count": _d("Number of price edits recorded for the ad (rows in price_history).", "derived"),
    "credit_monthly_payment_kgs": _d("Monthly payment of the site's car-loan offer (KGS), when the ad is eligible."),
    "credit_min_down_payment_pct": _d("Minimum down payment of that loan offer, percent."),
    # geography
    "region": _d("Region as the seller chose it: one of 7 oblasts, or a foreign country for vehicles still abroad («на заказ»)."),
    "region_code": _d("Short oblast code (chui, issyk_kul, talas, naryn, jalal_abad, osh, batken) or `abroad`.", "derived"),
    "city": _d("City / town / village."),
    "city_slug": _d("Latin slug of the city (site analytics)."),
    # seller
    "user_id": _d("FK -> users.user_id: the seller's account.", pii=True),
    "seller_name": _d("Seller display name on the ad.", pii=True),
    "seller_type": _d("private | dealer — the site's own seller classification (analytics)."),
    "seller_tariff": _d("The seller's subscription tariff (start, drive, …)."),
    "is_verified_seller": _d("Seller verified by the site (taken from the feed, not the detail).", "api"),
    "is_business_account": _d("The seller account is a business account."),
    "phones": _d("Contact phone numbers on the ad (list).", pii=True),
    "dealer_id": _d("FK -> dealers.dealer_id when the ad belongs to a dealer showroom."),
    "dealer_slug": _d("Dealer page slug (https://mashina.kg/dealers/<slug>)."),
    # engagement
    "views": _d("Ad views counter at scrape time."),
    "favorites": _d("Times added to favourites."),
    "contacts": _d("Times the contacts (phone) were revealed."),
    "messages": _d("Chat messages received."),
    "complaints": _d("Complaints filed against the ad."),
    "comments_count": _d("Public comments under the ad (see the comments subset)."),
    # status
    "status": _d("Ad status (the public feed only serves `active`)."),
    "is_urgent": _d("Marked «Срочно» (urgent sale)."),
    "is_new": _d("Flagged as new by the site."),
    "has_promotion": _d("The ad carries a paid promotion."),
    "promotions": _d("Active paid promotion types (vip, top, exclusive…)."),
    "promotions_raw": _d("JSON: the promotions as served — activated_at, expires_at, what each includes (vip, up…)."),
    "promo_type": _d("Promotion type, as site analytics reports it."),
    "paid_stickers": _d("Paid stickers on the ad (JSON)."),
    "moderator_comment": _d("Moderator's note, if any."),
    # identifiers
    "vin": _d("VIN, when the seller published it (rare).", pii=True),
    "license_plate": _d("Licence plate, when published (rare; in `license_plates` it is the item for sale).", pii=True),
    "video_url": _d("Link to a video of the vehicle."),
    # time
    "created_at": _d("Creation time, ISO-8601 in Bishkek time (+06:00), as served."),
    "updated_at": _d("Last edit time, ISO-8601 (+06:00)."),
    "upped_at": _d("Last time the ad was «поднято» (bumped to the top of the feed), ISO-8601."),
    "created_time": _d("created_at as Unix epoch seconds.", "derived"),
    "updated_time": _d("updated_at as Unix epoch seconds.", "derived"),
    "upped_time": _d("upped_at as Unix epoch seconds.", "derived"),
    # links
    "spec_id": _d("FK -> specs.spec_id: the catalog technical spec of this modification (cars, some motorcycles).", "derived"),
    "foto_ids": _d("FK list -> images.foto_id, in on-site order.", "crawler"),
    "image_count": _d("Number of photos the ad has on the site (≥ downloaded ones)."),
    "attributes_raw": _d("JSON: the untouched attribute list (slug, Russian name, data/input type, raw value) — nothing the flattening missed is lost."),
}

IMAGES: dict[str, FieldDoc] = {
    "foto_id": _d("PK. uuid4 assigned at download; also the file name.", "crawler"),
    "listing_id": _d("FK -> listings.ad_id."),
    "ad_id": _d("Same as listing_id, explicit for joins."),
    "image_id": _d("mashina.kg's own image id."),
    "position": _d("0-based position on the ad; 0 is the cover photo."),
    "is_main": _d("True for the cover photo (position 0).", "derived"),
    "source_hash": _d("The API's hash of the uploaded file — finds byte-identical uploads only."),
    "variant": _d("Which rendition was downloaded: fitted inside small 240×180, medium 640×480 or large 1200×900.", "crawler"),
    "url": _d("The URL that was downloaded."),
    "url_small": _d("CDN URL of the 240×180 variant."),
    "url_medium": _d("CDN URL of the 640×480 variant."),
    "url_large": _d("CDN URL of the 1200×900 variant."),
    "width": _d("Width of the downloaded file, px (measured).", "derived"),
    "height": _d("Height of the downloaded file, px (measured).", "derived"),
    "file_size": _d("Size of the downloaded file, bytes.", "derived"),
    "dhash": _d("64-bit perceptual difference hash (hex). Hamming distance ≤ ~10 ⇒ near-identical photo: finds re-posted cars across ads.", "derived"),
    "image": _d("The image itself (HF Image feature; decodes to PIL).", "crawler"),
}

USERS: dict[str, FieldDoc] = {
    "user_id": _d("PK. The seller's account id.", pii=True),
    "name": _d("Account display name.", pii=True),
    "avatar_url": _d("Avatar image URL.", pii=True),
    "is_business_account": _d("Business (company/dealer) account."),
    "reply_percentage": _d("Share of chats the seller answers, percent — the reputation signal."),
    "reply_time": _d("Typical reply time, in `reply_time_unit`."),
    "reply_time_unit": _d("Unit of reply_time: min | hour | day."),
    "rating": _d("Seller rating (0 when unrated)."),
    "reviews_count": _d("Number of reviews of the seller."),
    "site_ads_count": _d("The site's own count of the seller's active ads (all sections)."),
    "address": _d("Address shown on the seller card (businesses).", pii=True),
    "phones": _d("Account phone numbers.", pii=True),
    "registered_at": _d("Account creation time, ISO-8601."),
    "last_seen_at": _d("Last time the seller was online, ISO-8601 (as of scrape time).", pii=True),
    "is_online": _d("Online at scrape time."),
    "ads_count": _d("Listings by this seller in this dataset.", "derived"),
}

DEALERS: dict[str, FieldDoc] = {
    "dealer_id": _d("PK. Dealer id."),
    "slug": _d("Dealer page slug."),
    "name": _d("Dealer / showroom name."),
    "is_official": _d("Official brand dealer."),
    "is_active": _d("Dealer account active."),
    "profile_completed": _d("Dealer filled in its profile."),
    "description": _d("Dealer's self-description."),
    "email": _d("Public contact e-mail."),
    "website": _d("Website."),
    "address": _d("Showroom address."),
    "latitude": _d("Showroom latitude."),
    "longitude": _d("Showroom longitude."),
    "phones": _d("Public phone numbers."),
    "logo_url": _d("Logo image URL."),
    "banner_url": _d("Banner image URL."),
    "socials": _d("JSON: social links (instagram, facebook, youtube)."),
    "work_schedule": _d("JSON: opening hours, one entry per weekday (Mon..Sun)."),
    "rating": _d("Dealer rating."),
    "reviews_count": _d("Number of dealer reviews."),
    "site_ads_count": _d("The site's count of the dealer's active ads."),
    "currency_rate": _d("The dealer's own KGS per USD rate used for its prices."),
    "tariff": _d("Subscription product key."),
    "tariff_name": _d("Subscription product name."),
    "is_autoup": _d("Automatic daily bump enabled."),
    "autoup_time": _d("Time of the automatic bump."),
    "created_at": _d("Dealer account creation time."),
    "disabled_at": _d("When the dealer account was disabled, if ever."),
    "ads_count": _d("Listings by this dealer in this dataset.", "derived"),
}

SPECS: dict[str, FieldDoc] = {
    "spec_id": _d("PK. sha1 of spec_key (first 20 hex chars).", "derived"),
    "spec_key": _d("What identifies the catalog modification: «category | title | modification».", "derived"),
    "category_id": _d("Category the spec was fetched for."),
    "image_urls": _d("Catalog photos of the series/generation."),
    "sections_raw": _d("JSON: the untouched spec sections (label / value / unit, Russian)."),
    "listing_count": _d("Listings in this dataset that point at this spec.", "derived"),
}

PRICE_HISTORY: dict[str, FieldDoc] = {
    "change_id": _d("PK. «<ad_id>:<changed_time>».", "derived"),
    "listing_id": _d("FK -> listings.ad_id."),
    "changed_at": _d("When the price was edited, ISO-8601 (+06:00)."),
    "changed_time": _d("changed_at as Unix epoch seconds.", "derived"),
    "initial_price": _d("Price before the edit, in `currency`."),
    "current_price": _d("Price after the edit, in `currency`."),
    "currency": _d("Currency of the two prices."),
    "price_difference": _d("current − initial (negative = price drop)."),
}

COMMENTS: dict[str, FieldDoc] = {
    "comment_id": _d("PK. The API's comment id (or «<ad_id>:<n>» if it has none)."),
    "listing_id": _d("FK -> listings.ad_id."),
    "parent_id": _d("Comment this one replies to, if any."),
    "text": _d("Comment text.", pii=True),
    "author_name": _d("Commenter's display name.", pii=True),
    "created_at": _d("When it was posted, ISO-8601."),
    "raw": _d("JSON: the untouched comment object (shape was not observed at build time — see the guide).", pii=True),
}

MAKES: dict[str, FieldDoc] = {
    "make_key": _d("PK. «<category_id>:<make_id>» — a make belongs to one category's catalog.", "derived"),
    "make_id": _d("Catalog option id of the make (listings.make_id joins here)."),
    "category_id": _d("Category whose catalog lists the make."),
    "name": _d("Make name, as the catalog spells it."),
    "is_popular": _d("Shown among the popular makes in the site's filters."),
    "logo_url": _d("Make logo URL."),
    "listing_count": _d("Listings in this dataset with this make_id.", "derived"),
}

MODELS: dict[str, FieldDoc] = {
    "model_key": _d("PK. «<category_id>:<model_id>».", "derived"),
    "model_id": _d("Catalog option id of the model (listings.model_id joins here)."),
    "make_id": _d("FK -> makes.make_id."),
    "category_id": _d("Category whose catalog lists the model."),
    "name": _d("Model name, as the catalog spells it."),
    "is_popular": _d("Shown among the popular models in the site's filters."),
    "listing_count": _d("Listings in this dataset with this model_id.", "derived"),
}

GENERATIONS: dict[str, FieldDoc] = {
    "generation_key": _d("PK. «<category_id>:<generation_id>».", "derived"),
    "generation_id": _d("Catalog option id (listings.generation_id joins here)."),
    "category_id": _d("Category whose catalog lists the generation."),
    "name": _d("Full catalog name «Make Model Generation» (e.g. «Toyota Camry XV70 Рестайлинг»)."),
    "label": _d("Name + production years, as the site's filter shows it."),
    "year_from": _d("First production year."),
    "year_to": _d("Last production year; null = still in production."),
    "image_urls": _d("Catalog photos of the generation (1200×900)."),
    "listing_count": _d("Listings in this dataset with this generation_id.", "derived"),
}

CORE: dict[str, dict[str, FieldDoc]] = {
    "listings": LISTINGS,
    "users": USERS,
    "dealers": DEALERS,
    "specs": SPECS,
    "price_history": PRICE_HISTORY,
    "comments": COMMENTS,
    "makes": MAKES,
    "models": MODELS,
    "generations": GENERATIONS,
    "images": IMAGES,
}

#: Unit implied by a spec column's suffix — for the generated descriptions.
_UNITS = {
    "_mm": "mm", "_kg": "kg", "_l": "litres", "_cc": "cm³", "_hp": "hp", "_kw": "kW",
    "_nm": "N·m", "_rpm": "rpm", "_kmh": "km/h", "_s": "seconds", "_l_100km": "l/100 km",
}


def _spec_docs() -> dict[str, FieldDoc]:
    by_column: dict[str, list[str]] = {}
    for label, (column, _kind) in SPEC_LABELS.items():
        by_column.setdefault(column, []).append(label)
    docs = {}
    for column, labels in by_column.items():
        kind = SPEC_LABELS[labels[0]][1]
        unit = next((u for suffix, u in sorted(_UNITS.items(), key=lambda kv: -len(kv[0]))
                     if column.endswith(suffix)), None)
        names = " / ".join(f"«{x}»" for x in labels)
        what = f"Catalog spec {names}" + (f", {unit}" if unit else "")
        what += " (number; «-» on the site becomes null)." if kind == "num" else " (text)."
        docs[column] = FieldDoc(what, "api")
    return docs


def _attribute_docs(taxonomy: Taxonomy) -> dict[str, FieldDoc]:
    docs: dict[str, FieldDoc] = {}
    for spec in taxonomy.attributes.values():
        label = f" («{spec.label_ru}»)" if spec.label_ru else ""
        base = (spec.description or f"Attribute `{spec.slug}`") + label
        pii = spec.column in ("phones", "vin", "license_plate")
        if spec.kind == "mileage":
            docs.setdefault(spec.column, FieldDoc(f"{base} — number as entered.", "api"))
            docs.setdefault(f"{spec.column}_unit", FieldDoc("Unit of the entered mileage: km | mi.", "api"))
            docs.setdefault(f"{spec.column}_km", FieldDoc("Mileage converted to kilometres.", "derived"))
        elif spec.kind == "market":
            docs.setdefault(f"{spec.column}_position",
                            FieldDoc(f"{base}: the site's verdict — below_market / fair / above_market.", "api"))
            docs.setdefault(f"{spec.column}_low", FieldDoc("Lower bound of the site's market-price band.", "api"))
            docs.setdefault(f"{spec.column}_high", FieldDoc("Upper bound of the site's market-price band.", "api"))
        else:
            docs.setdefault(spec.column, FieldDoc(base, "api", pii))
    return docs


def field_docs(subset: str, taxonomy: Taxonomy) -> dict[str, FieldDoc]:
    """Every documented column of a subset (core + attributes / spec values)."""
    docs = dict(CORE.get(subset, {}))
    if subset == "listings":
        for column, doc in _attribute_docs(taxonomy).items():
            docs.setdefault(column, doc)
        for label in taxonomy.label_names:
            docs.setdefault(label, FieldDoc(f"Category label `{label}` (from the taxonomy).", "taxonomy"))
    elif subset == "specs":
        for column, doc in _spec_docs().items():
            docs.setdefault(column, doc)
    return docs


def describe(subset: str, column: str, docs: dict[str, FieldDoc]) -> FieldDoc:
    """The doc for a column, or an honest generic one for an unmapped column."""
    if column in docs:
        return docs[column]
    if subset == "specs" and column.startswith("spec_"):
        return FieldDoc("Catalog spec with no English mapping yet (label transliterated; text).")
    if subset == "listings":
        return FieldDoc(
            f"Attribute `{column}` — not in the taxonomy's attribute map; the column name is "
            "the API slug, normalised. See attributes_raw for its Russian name."
        )
    return FieldDoc(f"Column `{column}` (undocumented).")
