"""Network I/O + orchestration — the only modules that make requests."""

from .pipeline import Pipeline, make_client

__all__ = ["Pipeline", "make_client"]
