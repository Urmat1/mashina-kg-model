"""The board's sections, leaf categories and attribute map — loaded from YAML.

`constants.py` holds what is true of the *site* (endpoints, headers, spec labels).
Everything true of a *section* lives in a taxonomy file instead:

* ``categories`` — the leaf categories that become crawl streams, each classified on
  two axes (``section`` -> car / commercial / spec / moto / parts / services / buy,
  and ``deal`` -> sale / service / buy) plus behaviour flags:

  - ``catalog``     — titles are composed from the make → model catalog, so the
                      parser can recover ``make`` / ``model`` from them;
  - ``generations`` — the catalog also has generations (passenger cars, motorcycles);
  - ``specs``       — the ``characteristic`` endpoint serves a technical spec.

  Any other key on a category is a free-form label that becomes its own column.

* ``attributes`` — attribute *slug* -> English column + value kind + description.
  mashina names one concept differently per section (``fuel_type`` for cars,
  ``fuel_c`` for trucks; ``condition`` vs ``condition_parts``), which is exactly why
  the map collapses synonyms onto one column.  The ``kind`` pins the value type so
  the Parquet schema never wobbles between rows.  The ``description`` is embedded in
  the dataset (Parquet field metadata + the card's feature table).

A malformed file fails loudly at load time — same contract as ``config.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

#: Category-entry keys with a fixed meaning.  Anything else is a free-form label.
_RESERVED = frozenset({
    "section", "deal", "name", "name_en", "slug", "parent_id",
    "catalog", "generations", "specs",
})

#: Value kinds an attribute can be pinned to.
#:   int / float / bool / text — scalars;  list — a list of strings (multi-select,
#:   phones);  mileage — {value, suffix} -> number + unit + km;  market — the price
#:   deviation object;  json — anything else, kept as a JSON string.
KINDS = frozenset({"int", "float", "bool", "text", "list", "mileage", "market", "json"})


@dataclass(frozen=True, slots=True)
class Leaf:
    """One leaf category — a single crawl stream."""

    category_id: int
    section: str
    deal: str
    name: str
    name_en: str | None = None
    slug: str | None = None
    parent_id: int | None = None
    catalog: bool = False
    generations: bool = False
    specs: bool = False
    #: extra per-leaf labels, flattened into the listing row
    labels: dict[str, Any] = field(default_factory=dict)

    def classification(self) -> dict[str, Any]:
        """The columns this leaf contributes to a listing row."""
        return {
            "section": self.section,
            "deal": self.deal,
            "category_slug": self.slug,
            "category_name": self.name,
            "category_name_en": self.name_en,
            **self.labels,
        }


@dataclass(frozen=True, slots=True)
class AttributeSpec:
    """How one attribute slug lands in the listings table."""

    slug: str
    column: str
    kind: str
    description: str | None = None
    #: the site's own Russian label, for the feature dictionary
    label_ru: str | None = None


@dataclass(slots=True)
class Taxonomy:
    """A loaded taxonomy.  Immutable in practice; passed wherever categories are."""

    vertical: str
    title: str
    site_path: str
    leaves: dict[int, Leaf]
    attributes: dict[str, AttributeSpec]
    source: Path
    #: Optional long-form dataset guide, shipped as DATASET_GUIDE.md. Relative to
    #: the project root.
    guide: str | None = None

    # -- loading -----------------------------------------------------------

    @classmethod
    def load(cls, path: str | Path) -> Taxonomy:
        path = Path(path).resolve()
        if not path.exists():
            raise FileNotFoundError(f"categories file not found: {path}")
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            raise ValueError(f"{path}: expected a mapping at the top level")

        categories = raw.get("categories") or {}
        if not categories:
            raise ValueError(f"{path}: 'categories' is empty — a taxonomy needs at least one leaf")

        leaves: dict[int, Leaf] = {}
        for key, entry in categories.items():
            cid = _as_int(key, path, "category id")
            if not isinstance(entry, dict):
                raise ValueError(
                    f"{path}: category {cid} must be a mapping, got {type(entry).__name__}"
                )
            missing = {"section", "deal"} - entry.keys()
            if missing:
                raise ValueError(f"{path}: category {cid} is missing {sorted(missing)}")
            parent = entry.get("parent_id")
            leaves[cid] = Leaf(
                category_id=cid,
                section=str(entry["section"]),
                deal=str(entry["deal"]),
                name=str(entry.get("name") or ""),
                name_en=str(entry["name_en"]) if entry.get("name_en") else None,
                slug=str(entry["slug"]) if entry.get("slug") else None,
                parent_id=int(parent) if parent is not None else None,
                catalog=bool(entry.get("catalog", False)),
                generations=bool(entry.get("generations", False)),
                specs=bool(entry.get("specs", False)),
                labels={k: v for k, v in entry.items() if k not in _RESERVED},
            )

        attributes: dict[str, AttributeSpec] = {}
        for slug, spec in (raw.get("attributes") or {}).items():
            slug = str(slug)
            if isinstance(spec, str):
                spec = {"column": spec}
            if not isinstance(spec, dict) or not spec.get("column"):
                raise ValueError(f"{path}: attribute {slug!r} needs at least a `column`")
            kind = str(spec.get("kind") or "text")
            if kind not in KINDS:
                raise ValueError(
                    f"{path}: attribute {slug!r} has unknown kind {kind!r}; known: {sorted(KINDS)}"
                )
            attributes[slug] = AttributeSpec(
                slug=slug,
                column=str(spec["column"]),
                kind=kind,
                description=spec.get("description"),
                label_ru=spec.get("label_ru"),
            )

        return cls(
            vertical=str(raw.get("vertical") or path.stem),
            title=str(raw.get("title") or path.stem),
            site_path=str(raw.get("site_path") or "/"),
            leaves=leaves,
            attributes=attributes,
            source=path,
            guide=str(raw["guide"]) if raw.get("guide") else None,
        )

    # -- the scope vocabulary (what a run config may select) ---------------

    @property
    def sections(self) -> tuple[str, ...]:
        return tuple(sorted({leaf.section for leaf in self.leaves.values()}))

    @property
    def deals(self) -> tuple[str, ...]:
        return tuple(sorted({leaf.deal for leaf in self.leaves.values()}))

    @property
    def label_names(self) -> tuple[str, ...]:
        """Extra label columns this taxonomy adds to the listings table."""
        names: set[str] = set()
        for leaf in self.leaves.values():
            names.update(leaf.labels)
        return tuple(sorted(names))

    # -- lookups -----------------------------------------------------------

    def categories_for(self, sections: list[str], deals: list[str]) -> list[int]:
        """The leaf ids matching a scope of sections and deals."""
        wanted_sections, wanted_deals = set(sections), set(deals)
        return [
            cid
            for cid, leaf in self.leaves.items()
            if leaf.section in wanted_sections and leaf.deal in wanted_deals
        ]

    def classify(self, category_id: Any) -> Leaf | None:
        try:
            return self.leaves.get(int(category_id))
        except (TypeError, ValueError):
            return None

    def attribute(self, slug: str) -> AttributeSpec | None:
        return self.attributes.get(slug)

    @property
    def site_url(self) -> str:
        from .constants import BASE_URL

        return f"{BASE_URL}{self.site_path}"

    def __len__(self) -> int:
        return len(self.leaves)


def _as_int(value: Any, path: Path, what: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{path}: {what} must be an integer, got {value!r}") from None
