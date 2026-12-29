"""The dataset records, as dataclasses. ``to_dict()`` is what JSONL/Parquet consume.

Ten tables, linked by natural keys straight from mashina.kg's own namespace:

    listings ──┬── user_id        ──→ users           (seller account)
               ├── dealer_id      ──→ dealers         (dealer showroom, if any)
               ├── spec_id        ──→ specs           (catalog technical spec)
               ├── make_id        ──→ makes.make_id   ┐
               ├── model_id       ──→ models.model_id ├ the vehicle catalog
               └── generation_id  ──→ generations     ┘

    images         ── listing_id ──→ listings.ad_id
    price_history  ── listing_id ──→ listings.ad_id
    comments       ── listing_id ──→ listings.ad_id

Everything the API exposes about an ad is kept — ids, phones, both prices, the
market-deviation estimate, six engagement counters, promotion flags, the seller's
reply statistics, the full attribute list.  Nothing that cannot be re-derived is
dropped: the untouched attribute list rides along as ``attributes_raw``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any


class _Record:
    """``to_dict`` for the plain tables: every declared field, in order."""

    __slots__ = ()

    def to_dict(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}  # type: ignore[arg-type]


@dataclass(slots=True)
class Listing:
    """One ad.  ~70 declared fields + an open-ended ``attrs`` map of attributes.

    ``to_dict`` flattens ``labels`` and then ``attrs`` into the row with
    ``setdefault``, so neither can clobber a core field — the listings table ends up
    with more columns than the dataclass declares.  Labels go first because they
    come from the category (authoritative) rather than from a seller-filled field.
    """

    # identity & provenance
    ad_id: int                        # mashina's listing id — stable across crawls (PK)
    slug: str | None
    url: str | None
    pars_date: str | None             # when we scraped it (ISO-8601 UTC)

    # classification (from the crawl stream / category = authoritative)
    category_id: int | None
    parent_category_id: int | None
    section: str | None
    deal: str | None
    category_slug: str | None
    category_name: str | None
    category_name_en: str | None

    # content
    title: str | None
    description: str | None

    # vehicle identity (make/model/generation: attribute or catalog match)
    make: str | None
    make_id: int | None
    model: str | None
    model_id: int | None
    generation: str | None
    generation_id: int | None
    generation_year_from: int | None
    generation_year_to: int | None
    modification: str | None
    catalog_match: str | None         # attribute | generation | model | make | None

    # price
    price: float | None               # in `currency`, as the seller entered it
    currency: str | None              # KGS or USD — the original currency
    price_kgs: float | None           # the site's own conversion
    price_usd: float | None
    price_change_count: int | None    # rows in price_history for this ad
    credit_monthly_payment_kgs: float | None
    credit_min_down_payment_pct: float | None

    # geography
    region: str | None                # oblast — or a country, for cars still abroad
    region_code: str | None           # chui … batken, or "abroad"
    city: str | None
    city_slug: str | None

    # seller
    user_id: int | None
    seller_name: str | None
    seller_type: str | None           # private | dealer (site analytics)
    seller_tariff: str | None
    is_verified_seller: bool | None
    is_business_account: bool | None
    phones: list[str] | None          # PII — contact numbers on the ad
    dealer_id: int | None
    dealer_slug: str | None

    # engagement
    views: int | None
    favorites: int | None
    contacts: int | None
    messages: int | None
    complaints: int | None
    comments_count: int | None

    # status & promotion
    status: str | None
    is_urgent: bool | None
    is_new: bool | None
    has_promotion: bool | None
    promotions: list[str] | None      # active promotion types: vip, top, exclusive…
    promotions_raw: str | None        # JSON — activation / expiry / what each includes
    promo_type: str | None
    paid_stickers: str | None         # JSON
    moderator_comment: str | None

    # identifiers & media
    vin: str | None
    license_plate: str | None
    video_url: str | None

    # time
    created_at: str | None            # ISO-8601, Bishkek time, as served
    updated_at: str | None
    upped_at: str | None              # last paid/free "bump" to the top of the feed
    created_time: int | None          # Unix epoch seconds
    updated_time: int | None
    upped_time: int | None

    # catalog technical spec (see specs table)
    spec_id: str | None = None

    # media
    foto_ids: list[str] = field(default_factory=list)
    image_count: int = 0

    # extra classification columns contributed by the taxonomy leaf
    labels: dict[str, Any] = field(default_factory=dict)
    # open-ended attributes (flattened into the row)
    attrs: dict[str, Any] = field(default_factory=dict)
    #: the untouched attribute list (slug/name/type/value), for anything missed
    attributes_raw: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            f.name: getattr(self, f.name)
            for f in fields(self)
            if f.name not in ("attrs", "labels")
        }
        for key, value in self.labels.items():
            row.setdefault(key, value)
        for key, value in self.attrs.items():
            row.setdefault(key, value)
        return row


@dataclass(slots=True)
class Image(_Record):
    """One listing photo.  Links a file on disk to its listing."""

    foto_id: str                      # uuid4 (PK)
    listing_id: int                   # FK -> listings.ad_id
    ad_id: int                        # same as listing_id, explicit for joins
    image_id: int | None              # mashina's own image id
    position: int                     # 0-based order on the ad; 0 is the cover
    is_main: bool
    source_hash: str | None           # the API's upload hash (exact duplicates only)
    variant: str                      # which size was downloaded
    url: str | None                   # the URL that was downloaded
    url_small: str | None
    url_medium: str | None
    url_large: str | None
    width: int | None
    height: int | None
    file_size: int | None
    dhash: str | None                 # perceptual hash — near-duplicates across ads
    file_name: str | None = None      # raw JSONL only; not in the published Parquet


@dataclass(slots=True)
class User(_Record):
    """A seller account, from the ``user_short`` card embedded in every ad."""

    user_id: int                      # PK
    name: str | None
    avatar_url: str | None
    is_business_account: bool | None
    reply_percentage: float | None
    reply_time: float | None
    reply_time_unit: str | None
    rating: float | None
    reviews_count: int | None
    site_ads_count: int | None        # the site's own count of the seller's ads
    address: str | None
    phones: list[str] | None          # PII
    registered_at: str | None
    last_seen_at: str | None
    is_online: bool | None
    ads_count: int = 0                # derived: listings by this user in the dataset


@dataclass(slots=True)
class Dealer(_Record):
    """A dealer / showroom, from the ``dealer`` object embedded in its ads."""

    dealer_id: int                    # PK
    slug: str | None
    name: str | None
    is_official: bool | None
    is_active: bool | None
    profile_completed: bool | None
    description: str | None
    email: str | None
    website: str | None
    address: str | None
    latitude: float | None
    longitude: float | None
    phones: list[str] | None
    logo_url: str | None
    banner_url: str | None
    socials: str | None               # JSON {instagram, facebook, youtube…}
    work_schedule: str | None         # JSON, one entry per weekday
    rating: float | None
    reviews_count: int | None
    site_ads_count: int | None
    currency_rate: float | None       # the dealer's own KGS/USD rate
    tariff: str | None                # subscription product key
    tariff_name: str | None
    is_autoup: bool | None
    autoup_time: str | None
    created_at: str | None
    disabled_at: str | None
    ads_count: int = 0                # derived


@dataclass(slots=True)
class Spec:
    """A catalog technical spec — one per distinct modification, shared by its ads."""

    spec_id: str                      # PK — sha1 of spec_key
    spec_key: str                     # category | title | modification
    category_id: int | None
    image_urls: list[str] | None      # the catalog's series photos
    sections_raw: str | None          # JSON — the untouched spec sections
    values: dict[str, Any] = field(default_factory=dict)   # flattened, English columns
    listing_count: int = 0            # derived

    def to_dict(self) -> dict[str, Any]:
        row = {
            "spec_id": self.spec_id, "spec_key": self.spec_key,
            "category_id": self.category_id, "image_urls": self.image_urls,
        }
        for key, value in self.values.items():
            row.setdefault(key, value)
        row["sections_raw"] = self.sections_raw
        row["listing_count"] = self.listing_count
        return row


@dataclass(slots=True)
class PriceChange(_Record):
    """One price edit on an ad (the API's ``price_history``)."""

    change_id: str                    # PK — "<ad_id>:<changed_time>"
    listing_id: int                   # FK -> listings.ad_id
    changed_at: str | None
    changed_time: int | None
    initial_price: float | None
    current_price: float | None
    currency: str | None
    price_difference: float | None


@dataclass(slots=True)
class Comment(_Record):
    """A public comment under an ad.  Shape is best-effort: see the dataset guide."""

    comment_id: str                   # PK — the API id, or "<ad_id>:<n>"
    listing_id: int                   # FK -> listings.ad_id
    parent_id: str | None
    text: str | None
    author_name: str | None
    created_at: str | None
    raw: str | None                   # JSON — the untouched comment object


@dataclass(slots=True)
class Make(_Record):
    """A make in one category's catalog (Toyota for cars, КамАЗ for trucks…)."""

    make_key: str                     # PK — "<category_id>:<make_id>"
    make_id: int
    category_id: int
    name: str | None
    is_popular: bool | None
    logo_url: str | None
    listing_count: int = 0            # derived


@dataclass(slots=True)
class Model(_Record):
    """A model of one make, in one category's catalog."""

    model_key: str                    # PK — "<category_id>:<model_id>"
    model_id: int
    make_id: int
    category_id: int
    name: str | None
    is_popular: bool | None
    listing_count: int = 0            # derived


@dataclass(slots=True)
class Generation(_Record):
    """A model generation (passenger cars, motorcycles) — the full catalog name."""

    generation_key: str               # PK — "<category_id>:<generation_id>"
    generation_id: int
    category_id: int
    name: str | None                  # "BMW X5 IV (G05/G18)" — make + model + generation
    label: str | None                 # name + production years
    year_from: int | None
    year_to: int | None
    image_urls: list[str] | None
    listing_count: int = 0            # derived
