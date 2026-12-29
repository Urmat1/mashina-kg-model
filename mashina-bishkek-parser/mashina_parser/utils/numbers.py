"""Numeric extraction from the site's free-form strings."""

from __future__ import annotations

import re

_NUMBER = re.compile(r"-?\d+(?:[.,]\d+)?")


def to_int(value: object | None) -> int | None:
    """'2019' -> 2019, 2019.0 -> 2019, '15 объявлений' -> 15. Booleans are not numbers."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    f = to_float(value)
    return int(f) if f is not None else None


def to_float(value: object | None) -> float | None:
    """'77000 km' -> 77000.0 ; '2,5' -> 2.5 ; '55 896 ⃀' -> 55896.0 ; '-' -> None.

    Spaces (incl. NBSP / thin spaces) are treated as thousands separators, so a
    formatted amount survives; the first number in the string wins.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = re.sub(r"(?<=\d)[ \xa0  ](?=\d{3}\b)", "", str(value))
    m = _NUMBER.search(text)
    return float(m.group(0).replace(",", ".")) if m else None
