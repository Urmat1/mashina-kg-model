"""Parse a ``characteristic`` payload (catalog technical spec) into a Spec record.

The spec belongs to the *modification* in the site's catalog, not to the ad: every
"Toyota Camry XV70 2.5 AT (181 л.с.)" serves the same dimensions and engine data.
So the crawler fetches it once per distinct ``spec_key`` and every listing points at
it through ``spec_id`` — ~55 000 car ads collapse onto far fewer specs, and the
saved requests are the bulk of what the detail stage would otherwise spend.

The payload is ``{sections: [{title, items: [{label, value, unit}]}], images, …}``.
Labels map to English columns through ``constants.SPEC_LABELS`` (synonyms collapse:
«Количество цилиндров» and «Число цилиндров» are both ``cylinders``); an unknown
label becomes ``spec_<transliterated label>``.  The untouched sections are kept in
``sections_raw``.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..constants import SPEC_LABELS
from ..models import Spec
from ..utils import Transliterator, clean_text, to_float


def spec_key(category_id: int | None, title: str | None, modification: str | None) -> str:
    """What identifies one catalog modification: category + composed title + trim."""
    return f"{category_id}|{clean_text(title) or ''}|{clean_text(modification) or ''}"


def spec_id_for(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]


class SpecParser:
    """characteristic JSON -> :class:`Spec`."""

    def __init__(self, translit: Transliterator | None = None) -> None:
        self.translit = translit or Transliterator()

    def parse(self, payload: Any, key: str, category_id: int | None) -> Spec | None:
        if not isinstance(payload, dict):
            return None
        sections = payload.get("sections") or []
        if not sections:
            return None

        values: dict[str, Any] = {}
        for section in sections:
            for item in section.get("items") or []:
                label = clean_text(item.get("label"))
                if not label:
                    continue
                column, kind = SPEC_LABELS.get(label) or (
                    "spec_" + self.translit.slugify(label), "text"
                )
                raw = clean_text(item.get("value"))
                value = to_float(raw) if kind == "num" else (None if raw in (None, "-") else raw)
                # a label can repeat across sections; the first real value wins
                if values.get(column) is None:
                    values[column] = value

        images = [str(u) for u in (payload.get("images") or []) if u]
        raw_payload = {k: payload.get(k) for k in ("sections", "sizes", "common", "body_image")}
        return Spec(
            spec_id=spec_id_for(key),
            spec_key=key,
            category_id=category_id,
            image_urls=images or None,
            sections_raw=json.dumps(raw_payload, ensure_ascii=False),
            values=values,
        )
