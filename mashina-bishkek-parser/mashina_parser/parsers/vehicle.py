"""The vehicle catalog: option rows -> records, and title -> make / model / generation.

**Why this module exists.**  A passenger-car detail payload carries ``make`` and
``modification`` as attributes but *not* ``model`` or ``generation`` — those two
exist only inside the title, which the site composes from its own catalog:

    "BMW X5 IV (G05/G18) 40i 3.0 AT 4WD"
     └make┘└model┘└─generation─┘└─trim─┘     catalog name of the generation:
     └──── "BMW X5 IV (G05/G18)" ────┘       make + model + generation

Motorcycles, trucks and special machinery are the same minus generations ("Benda
Napoleon 500", "КамАЗ 65115"), and their payloads usually lack even ``make``.  So
the catalog stage downloads the option lists (makes per category, models per make,
generations per category) and :class:`VehicleCatalog` recovers the identity by
**longest-prefix match on whole words** against those names.  It never guesses: a
title that matches no catalog name gets nulls, and ``catalog_match`` records how
deep the match went (``generation`` > ``model`` > ``make``).

Measured on 301 car titles during recon: 98.7 % matched a generation.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import chain
from typing import Any

from ..models import Generation, Make, Model
from ..utils import to_int

# ---------------------------------------------------------------------------
# option rows -> records (used by the catalog stage)
# ---------------------------------------------------------------------------


def make_rows(options: Iterable[dict[str, Any]], category_id: int) -> list[Make]:
    rows = []
    for o in options:
        if o.get("id") is None:
            continue
        meta = o.get("meta") or {}
        rows.append(Make(
            make_key=f"{category_id}:{o['id']}",
            make_id=int(o["id"]),
            category_id=category_id,
            name=o.get("value") or o.get("label"),
            is_popular=o.get("is_popular"),
            logo_url=meta.get("icon") if isinstance(meta, dict) else None,
        ))
    return rows


def model_rows(options: Iterable[dict[str, Any]], category_id: int, make_id: int) -> list[Model]:
    rows = []
    for o in options:
        if o.get("id") is None:
            continue
        rows.append(Model(
            model_key=f"{category_id}:{o['id']}",
            model_id=int(o["id"]),
            make_id=int(o.get("parent_option_id") or make_id),
            category_id=category_id,
            name=o.get("value") or o.get("label"),
            is_popular=o.get("is_popular"),
        ))
    return rows


def generation_rows(options: Iterable[dict[str, Any]], category_id: int) -> list[Generation]:
    rows = []
    for o in options:
        if o.get("id") is None:
            continue
        meta = o.get("meta") or {}
        images = [im.get("big") for im in (meta.get("images") or []) if isinstance(im, dict)]
        rows.append(Generation(
            generation_key=f"{category_id}:{o['id']}",
            generation_id=int(o["id"]),
            category_id=category_id,
            name=o.get("value"),
            label=o.get("label"),
            year_from=to_int(meta.get("year_from")),
            year_to=to_int(meta.get("year_to")),
            image_urls=[u for u in images if u] or None,
        ))
    return rows


# ---------------------------------------------------------------------------
# the modification string
# ---------------------------------------------------------------------------

_VOLUME = re.compile(r"(?:^|\s)(\d{1,2}\.\d)(?:d|hyb|t|i)?(?=\s|$)")
_HP = re.compile(r"\((\d+)\s*л\.\s?с\.?\)")
_KW = re.compile(r"\((\d+)\s*кВт\)")

#: metric horsepower per kilowatt
_HP_PER_KW = 1.35962


def parse_modification(text: str | None) -> tuple[float | None, int | None]:
    """``'40i 3.0 AT (340 л.с.) 4WD'`` -> ``(3.0, 340)``; ``'Electro AT (210 кВт)'``
    -> ``(None, 286)``.

    A car's detail payload has no engine-volume or power attribute — but the
    catalog's modification name always states them, in a fixed shape:
    ``[trim] <litres>[d|hyb] <gearbox> (<power> л.с. | <power> кВт) [4WD]``.
    Electric power in kW is converted to metric hp so the column stays comparable.
    """
    if not text:
        return None, None
    vol = _VOLUME.search(text)
    volume = float(vol.group(1)) if vol else None
    hp = _HP.search(text)
    if hp:
        return volume, int(hp.group(1))
    kw = _KW.search(text)
    return volume, round(int(kw.group(1)) * _HP_PER_KW) if kw else None


# ---------------------------------------------------------------------------
# matching
# ---------------------------------------------------------------------------


def fold(text: str | None) -> str:
    """Case-, ё- and whitespace-insensitive form used for every comparison."""
    if not text:
        return ""
    return re.sub(r"\s+", " ", text.casefold().replace("ё", "е")).strip()


#: Lead words some sellers put before a catalog-composed title («Продажа МТЗ 82»).
#: Stripped before matching — never from the stored title.
LEAD_WORDS = ("продажа", "продаю", "продается", "продам", "срочно")


def _strip_lead_words(text: str) -> str:
    changed = True
    while changed:
        changed = False
        for word in LEAD_WORDS:
            if text.startswith(word + " "):
                text, changed = text[len(word) + 1:].lstrip(" ,.:!-"), True
    return text


def _starts_with_word(text: str, prefix: str) -> bool:
    """``text`` begins with ``prefix`` as whole words ("Kia K5" does not match "Kia K")."""
    return bool(prefix) and (text == prefix or text.startswith(prefix + " "))


@dataclass(slots=True)
class VehicleMatch:
    """What the catalog says the title is.  Every field may be None."""

    make: str | None = None
    make_id: int | None = None
    model: str | None = None
    model_id: int | None = None
    generation: str | None = None
    generation_id: int | None = None
    year_from: int | None = None
    year_to: int | None = None
    #: deepest level matched: generation | model | make | attribute | None
    level: str | None = None


class VehicleCatalog:
    """Longest-prefix matcher over one or more categories' option lists.

    Built from plain row dicts (the JSONL the catalog stage wrote), so a worker
    process can load it from disk without pickling anything.
    """

    def __init__(self, makes: Iterable[dict], models: Iterable[dict],
                 generations: Iterable[dict]) -> None:
        # category -> [(folded name, row)], longest first
        self._makes: dict[int, list[tuple[str, dict]]] = defaultdict(list)
        self._make_by_name: dict[tuple[int, str], dict] = {}
        for row in makes:
            name = fold(row.get("name"))
            if not name:
                continue
            cat = int(row["category_id"])
            self._makes[cat].append((name, row))
            self._make_by_name.setdefault((cat, name), row)
        for entries in self._makes.values():
            entries.sort(key=lambda e: -len(e[0]))

        # (category, make_id) -> [(folded model name, row)], longest first
        self._models: dict[tuple[int, int], list[tuple[str, dict]]] = defaultdict(list)
        for row in models:
            name = fold(row.get("name"))
            if name:
                self._models[(int(row["category_id"]), int(row["make_id"]))].append((name, row))
        for entries in self._models.values():
            entries.sort(key=lambda e: -len(e[0]))

        # (category, folded make name) -> [(folded generation name, row)], longest
        # first.  Bucketing by make keeps a match to a few dozen comparisons
        # instead of scanning all ~7 000 car generations for every ad.
        self._generations: dict[tuple[int, str], list[tuple[str, dict]]] = defaultdict(list)
        for row in generations:
            name = fold(row.get("name"))
            if not name:
                continue
            cat = int(row["category_id"])
            make = next((m for m, _ in self._makes.get(cat, ()) if _starts_with_word(name, m)), "")
            self._generations[(cat, make)].append((name, row))
        for entries in self._generations.values():
            entries.sort(key=lambda e: -len(e[0]))

    @classmethod
    def from_storage(cls, storage) -> VehicleCatalog:
        return cls(storage.makes.rows(), storage.models.rows(), storage.generations.rows())

    @classmethod
    def from_raw_dir(cls, raw_dir) -> VehicleCatalog:
        """Load straight from the JSONL files — what a worker process does."""
        from pathlib import Path

        from ..storage import iter_jsonl

        raw = Path(raw_dir)
        return cls(iter_jsonl(raw / "makes.jsonl"), iter_jsonl(raw / "models.jsonl"),
                   iter_jsonl(raw / "generations.jsonl"))

    def __bool__(self) -> bool:
        return bool(self._makes)

    # -- public ------------------------------------------------------------

    def match_make(self, category_id: int, title: str | None) -> dict | None:
        """The longest catalog make the title starts with, or None."""
        t = _strip_lead_words(fold(title))
        return next((row for name, row in self._makes.get(category_id, ())
                     if _starts_with_word(t, name)), None)

    def find_make(self, category_id: int, name: str | None) -> dict | None:
        """Exact (folded) lookup of a make by name."""
        return self._make_by_name.get((category_id, fold(name)))

    def match(self, category_id: int, title: str | None,
              make_hint: str | None = None) -> VehicleMatch:
        """Recover make → model → generation from a catalog-composed title."""
        out = VehicleMatch()
        t = _strip_lead_words(fold(title))
        if not t:
            return out

        make_row = self.find_make(category_id, make_hint) if make_hint else None
        if make_row is None:
            make_row = self.match_make(category_id, t)
        if make_row is None:
            if make_hint:  # the payload named a make the catalog does not know
                out.make, out.level = make_hint, "attribute"
            return out

        out.make, out.make_id, out.level = make_row.get("name"), int(make_row["make_id"]), "make"
        make_f = fold(out.make)
        rest = t[len(make_f):].strip() if _starts_with_word(t, make_f) else t

        model_row = next((row for name, row in self._models.get((category_id, out.make_id), ())
                          if _starts_with_word(rest, name)), None)
        if model_row is not None:
            out.model, out.model_id = model_row.get("name"), int(model_row["model_id"])
            out.level = "model"

        prefix = f"{make_f} {fold(out.model)}" if out.model else make_f
        # the make's own bucket first, then generations no make claimed at load time
        candidates = chain(self._generations.get((category_id, make_f), ()),
                           self._generations.get((category_id, ""), ()))
        for name, row in candidates:
            if _starts_with_word(name, prefix) and _starts_with_word(t, name):
                out.generation = row.get("name")
                out.generation_id = int(row["generation_id"])
                out.year_from, out.year_to = row.get("year_from"), row.get("year_to")
                out.level = "generation"
                break
        return out
