"""HuggingFace dataset packaging (+ the embedded data dictionary)."""

from .hf_builder import HFDatasetBuilder
from .schema import FieldDoc, describe, field_docs

__all__ = ["FieldDoc", "HFDatasetBuilder", "describe", "field_docs"]
