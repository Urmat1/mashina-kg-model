"""Time helpers.

mashina.kg timestamps are absolute ISO-8601 strings in Bishkek time
(``2026-11-24T23:43:39.513749+06:00``).  We keep the string exactly as served *and*
a Unix epoch (seconds, UTC), so a consumer can sort on the integer and read the
string — same convention as the lalafo and house.kg datasets.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

#: Bishkek is UTC+6 all year (no DST).
BISHKEK = timezone(timedelta(hours=6))


def iso_to_epoch(value: object | None) -> int | None:
    """'2026-11-24T23:43:39.513749+06:00' -> 1795542219. None for missing/invalid.

    A naive timestamp (no offset) is read as Bishkek time (+06:00), which is what
    the API means by it.
    """
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=BISHKEK)
    return int(dt.timestamp())


def now_iso() -> str:
    """Current UTC time, ISO-8601 with a ``Z`` suffix (the ``pars_date`` format)."""
    return datetime.now(tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
