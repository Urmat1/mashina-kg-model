"""JSON parsers — the only modules that know the shape of the API payload.

None of them make a request; each takes a decoded JSON object and returns records,
which makes them testable against a saved response (see ``tests/``).
"""

from .comments import parse_comments
from .listing import ImageRef, ListingParser, ParsedAd
from .spec import SpecParser, spec_id_for, spec_key
from .vehicle import (
    VehicleCatalog,
    VehicleMatch,
    generation_rows,
    make_rows,
    model_rows,
    parse_modification,
)

__all__ = [
    "ImageRef", "ListingParser", "ParsedAd", "SpecParser", "VehicleCatalog",
    "VehicleMatch", "generation_rows", "make_rows", "model_rows", "parse_comments",
    "parse_modification", "spec_id_for", "spec_key",
]
