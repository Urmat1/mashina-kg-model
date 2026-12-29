"""Site-wide constants + every API contract detail — patch here when mashina.kg changes.

mashina.kg is a Next.js app whose data comes from one public JSON API on a separate
host, ``api.mashina.kg``.  Unlike lalafo.kg there is **no Cloudflare challenge**: a
plain HTTPS GET with ordinary headers returns JSON, so there is no browser warm-up
and no cookie to keep alive.

What lives here is what is true of the **site**:

* ``Api``           — hosts, paths, query knobs, the headers the frontend sends;
* ``OptionAttr``    — attribute ids of the make → model → generation cascade;
* ``IMAGE_VARIANTS``— the three renditions the image CDN serves;
* ``REGION_CODES``  — oblast name → short code (``chui``, ``osh``…, or ``abroad``);
* ``SPEC_LABELS``   — Russian technical-spec label → English column (+ kind).

What is true of one **section** of the board — its leaf categories, its attribute
map, whether it has a vehicle catalog or technical specs — is *not* here: it lives
in the taxonomy YAML under ``configs/categories/`` and is loaded by ``taxonomy.py``.

Recon notes (2026-11): the endpoint list below was read from the frontend bundle
(its ``API_ROUTES`` table) and verified by hand.  ``robots.txt`` on both hosts
carries ``Content-Signal: search=yes, ai-train=no, use=reference`` — see the README.
"""

from __future__ import annotations

from typing import Literal

# ---------------------------------------------------------------------------
# API surface
# ---------------------------------------------------------------------------

#: Public site — used only to build human-readable ad URLs.
BASE_URL = "https://mashina.kg"

#: The JSON API the frontend calls for public data (``apiGetPublic`` in the bundle).
API_BASE = "https://api.mashina.kg/api/mbank-proxy/v1"


#: The only city this parser collects — the Russian name as the site shows it.
CITY = "Бишкек"


class Api:
    """Endpoint templates and the header set the frontend sends."""

    #: Paginated listing feed. Filter with ``category_id`` (a parent id aggregates
    #: its children). **No feed cap**: it pages to the very last row, unlike lalafo.
    LISTINGS = "/ads/listings"

    #: ``{"count": N}`` — the board's total, for the coverage report.
    COUNT_TOTAL = "/ads/count-total"

    #: Full ad by slug: every attribute, phone, seller card, dealer, price history.
    #: (``/ads/slug/{slug}`` and ``/ads/{id}`` answer 405 — the detail lives here.)
    DETAIL = "/ads/{slug}/detail"

    #: Catalog technical spec of the ad's modification (dimensions, engine,
    #: transmission…).  Passenger cars and some motorcycles only; 404 elsewhere.
    CHARACTERISTIC = "/ads/slug/{slug}/characteristic"

    #: Public comments under an ad (``items/total/page/size/pages``).
    COMMENTS = "/ads/{id}/comments"

    #: The whole category forest (``children`` nested).
    CATEGORIES = "/categories"

    #: Attribute schema of one category — what a seller can fill in.
    CATEGORY_ATTRIBUTES = "/categories/{id}/attributes"

    #: Options of one select attribute, e.g. makes; ``parent_option_id`` walks the
    #: cascade (make → models).  The attribute is addressed by its numeric id.
    OPTIONS = "/ads/{attribute_id}/options"

    #: Max page size the feed honours (100 works, 500 is rejected).
    PAGE_SIZE = 100

    #: Stable order for pagination: newest first by creation time.  The default
    #: order sorts by ``upped_at`` (paid "bumps"), which reshuffles while you page.
    SORT = {"sort_by": "created_at", "order": "desc"}

    @staticmethod
    def headers(user_agent: str) -> dict[str, str]:
        return {
            "User-Agent": user_agent,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "ru-RU,ru;q=0.9",
            "Origin": BASE_URL,
            "Referer": BASE_URL + "/",
        }

    @classmethod
    def listings_params(cls, category_id: int, page: int, size: int | None = None,
                        city: str | None = None) -> dict:
        """``city`` is the Russian name as the site shows it («Бишкек»); the slug
        (``bishkek``) matches nothing."""
        params = {"category_id": category_id, "page": page,
                  "size": size or cls.PAGE_SIZE, **cls.SORT}
        if city:
            params["city"] = city
        return params

    @classmethod
    def detail_path(cls, slug: str) -> str:
        return cls.DETAIL.format(slug=slug)

    @classmethod
    def characteristic_path(cls, slug: str) -> str:
        return cls.CHARACTERISTIC.format(slug=slug)

    @classmethod
    def comments_path(cls, ad_id: int) -> str:
        return cls.COMMENTS.format(id=ad_id)

    @classmethod
    def options_path(cls, attribute_id: int) -> str:
        return cls.OPTIONS.format(attribute_id=attribute_id)

    @staticmethod
    def ad_url(slug: str) -> str:
        return f"{BASE_URL}/details/{slug}"


class OptionAttr:
    """Numeric ids of the cascade attributes (``/ads/{id}/options``).

    The detail payload of a passenger car carries ``make`` and ``modification`` but
    **not** ``model`` or ``generation`` — those exist only in the title.  The
    catalog stage downloads these option lists so the parser can recover them.
    """

    MAKE = 16
    MODEL = 17
    GENERATION = 13


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------

#: Config name -> key in the API's image object.  Three webp renditions, each
#: *fitted inside* a box — small 240×180, medium 640×480, large 1200×900 — so a
#: portrait photo is e.g. 675×900.  Measured mean of `large`: ~130 KB (2026-11).
#: There is no "original" variant.
ImageVariant = Literal["small", "medium", "large"]
IMAGE_VARIANTS: dict[str, str] = {"small": "thumb", "medium": "medium", "large": "big"}


# ---------------------------------------------------------------------------
# Geography
# ---------------------------------------------------------------------------
#
# The ad itself carries `region` and `city` as attributes (no lookup table needed,
# unlike lalafo).  `region` is one of the seven oblasts *or a foreign country* —
# a car still abroad, sold «на заказ».  The short code mirrors the house.kg /
# lalafo `region` convention so analyses transfer; Bishkek and Osh cities fold
# into their oblasts as they do there.

REGIONS: tuple[str, ...] = (
    "chui", "issyk_kul", "talas", "naryn", "jalal_abad", "osh", "batken",
)

REGION_CODES: dict[str, str] = {
    "Чуйская область": "chui",
    "Бишкек": "chui",
    "г. Бишкек": "chui",
    "Иссык-Кульская область": "issyk_kul",
    "Таласская область": "talas",
    "Нарынская область": "naryn",
    "Джалал-Абадская область": "jalal_abad",
    "Ошская область": "osh",
    "Ош": "osh",
    "г. Ош": "osh",
    "Баткенская область": "batken",
}

#: Value of `region_code` when `region` names a country rather than an oblast.
ABROAD = "abroad"


def region_code(region: str | None) -> str | None:
    """Oblast code, ``"abroad"`` for any other non-empty region, None if missing."""
    if not region:
        return None
    return REGION_CODES.get(region.strip(), ABROAD)


# ---------------------------------------------------------------------------
# Technical specs (the `characteristic` endpoint)
# ---------------------------------------------------------------------------
#
# The spec is a list of sections («Кузов», «Двигатель»…) of {label, value, unit}.
# Labels repeat across sections and vehicle kinds with small spelling changes
# (cars say «Количество цилиндров», motorcycles «Число цилиндров»), so the map is
# by label and synonyms collapse onto one column.  `num` columns are parsed to a
# float (a "-" placeholder becomes null); `text` columns keep the string.  An
# unmapped label is never dropped: it becomes `spec_<transliterated label>` (text),
# and the untouched sections are always kept in `sections_raw`.

SpecKind = Literal["num", "text"]

SPEC_LABELS: dict[str, tuple[str, SpecKind]] = {
    # body / dimensions
    "Тип кузова": ("body_type", "text"),
    "Количество дверей": ("doors", "num"),
    "Количество мест": ("seats", "text"),              # can be a list: "5, 7"
    "Длина": ("length_mm", "num"),
    "Полная длина": ("length_mm", "num"),
    "Ширина": ("width_mm", "num"),
    "Полная ширина": ("width_mm", "num"),
    "Высота": ("height_mm", "num"),
    "Полная высота": ("height_mm", "num"),
    "Колесная база": ("wheelbase_mm", "num"),
    "Колея передняя": ("front_track_mm", "num"),
    "Колея задняя": ("rear_track_mm", "num"),
    "Дорожный просвет": ("ground_clearance_mm", "num"),
    "Объем багажника минимальный": ("trunk_min_l", "num"),
    "Объем багажника максимальный": ("trunk_max_l", "num"),
    # engine
    "Тип двигателя": ("engine_type", "text"),
    "Объем двигателя": ("engine_displacement_cc", "num"),
    "Объем": ("engine_displacement_cc", "num"),
    "Мощность": ("engine_power_hp", "num"),
    "Мощность (кВт)": ("engine_power_kw", "num"),
    "Мощность при оборотах": ("power_rpm", "num"),
    "Крутящий момент": ("torque_nm", "num"),
    "Обороты максимального крутящего момента": ("torque_rpm", "num"),
    "Система питания": ("fuel_system", "text"),
    "Расположение цилиндров": ("cylinder_layout", "text"),
    "Количество цилиндров": ("cylinders", "num"),
    "Число цилиндров": ("cylinders", "num"),
    "Степень сжатия": ("compression_ratio", "num"),
    "Количество клапанов на цилиндр": ("valves_per_cylinder", "num"),
    "Наличие турбонаддува": ("turbocharging", "text"),
    "Расположение двигателя": ("engine_position", "text"),
    "Топливо": ("fuel_grade", "text"),
    "Диаметр цилиндра и ход поршня": ("bore_stroke_mm", "text"),
    "Число тактов": ("engine_strokes", "text"),
    "Система охлаждения": ("cooling", "text"),
    "Стартер": ("starter", "text"),
    # transmission
    "Тип КПП": ("gearbox_type", "text"),
    "Тип коробки передач": ("gearbox_type", "text"),
    "Кол-во передач": ("gears", "num"),
    "Привод": ("drive", "text"),
    "Тип привода": ("drive", "text"),
    "Тип трансмисии": ("final_drive", "text"),         # sic — chain / belt / shaft
    # chassis
    "Передние тормоза": ("front_brakes", "text"),
    "Задние тормоза": ("rear_brakes", "text"),
    "Тип передней подвески": ("front_suspension", "text"),
    "Тип задней подвески": ("rear_suspension", "text"),
    "Размер шин": ("tire_sizes", "text"),
    # mass & performance
    "Снаряженная масса автомобиля": ("curb_weight_kg", "num"),
    "Масса": ("curb_weight_kg", "num"),
    "Допустимая полная масса": ("gross_weight_kg", "num"),
    "Максимальная нагрузка": ("payload_kg", "num"),
    "Грузоподъемность": ("payload_kg", "num"),
    "Объем топливного бака": ("fuel_tank_l", "num"),
    "Топливный бак": ("fuel_tank_l", "num"),
    "Расход топлива в городе на 100 км": ("fuel_city_l_100km", "num"),
    "Расход топлива на шоссе на 100 км": ("fuel_highway_l_100km", "num"),
    "Расход топлива в смешанном цикле на 100 км": ("fuel_mixed_l_100km", "num"),
    "Максимальная скорость": ("max_speed_kmh", "num"),
    "Время разгона (0-100 км/ч)": ("acceleration_0_100_s", "num"),
    "Экологический стандарт": ("emission_standard", "text"),
    # motorcycles
    "Тип": ("vehicle_type", "text"),
}


# ---------------------------------------------------------------------------
# Misc
# ---------------------------------------------------------------------------

#: Default User-Agent: honest about being a research crawler.  Override in the run
#: config (`http.user_agent`) — e.g. to add a contact address for the site owner.
DEFAULT_USER_AGENT = "mashina-kg-parser/1.0 (academic research crawler; python-requests)"
