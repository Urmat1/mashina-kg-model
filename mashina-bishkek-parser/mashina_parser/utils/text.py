"""Text normalisation: transliteration, column names, whitespace.

mashina.kg names its attributes with English-ish *slugs* (``year``, ``fuel_type``),
but not all of them are clean (``Accounting``, ``availibility``, ``km, mi``, ``1``),
and its technical-spec labels are Russian («Мощность», «Колесная база»).  Known names
are mapped to English columns in the taxonomy / ``constants.SPEC_LABELS``; anything
unknown is normalised or transliterated instead of being dropped, so a new site field
still reaches the dataset and can be promoted to a proper mapping later.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: Cyrillic -> latin. A dataclass rather than a module constant so a subclass can
#: swap in a different scheme without patching code.
DEFAULT_TRANSLIT: dict[str, str] = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    # Kyrgyz-specific
    "ң": "n", "ө": "o", "ү": "u",
}


@dataclass(slots=True)
class Transliterator:
    """Turns arbitrary Russian/Kyrgyz/English text into a snake_case ASCII slug."""

    table: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_TRANSLIT))
    separators: str = " _-/,.()"

    def slugify(self, text: str) -> str:
        """'Кол-во передач' -> 'kol_vo_peredach'. Never returns an empty string."""
        out: list[str] = []
        for ch in text.strip().lower():
            if ch in self.table:
                out.append(self.table[ch])
            elif ch.isascii() and ch.isalnum():
                out.append(ch)
            elif ch in self.separators or ch.isspace():
                out.append("_")
        slug = re.sub(r"_+", "_", "".join(out)).strip("_")
        return slug or "field"


_TRANSLIT = Transliterator()


def column_name(slug: str) -> str:
    """Make any attribute slug a safe snake_case column name.

    ``'Accounting'`` -> ``'accounting'``, ``'km, mi'`` -> ``'km_mi'``, ``'1'`` ->
    ``'attr_1'`` (a column must not start with a digit).
    """
    name = _TRANSLIT.slugify(slug)
    return f"attr_{name}" if name[0].isdigit() else name


def clean_text(value: object | None) -> str | None:
    """Collapse runs of spaces/tabs/NBSP (newlines are kept); empty becomes None."""
    if value is None:
        return None
    text = str(value).replace("\r\n", "\n")
    cleaned = re.sub(r"[ \t\xa0  ]+", " ", text).strip()
    return cleaned or None
