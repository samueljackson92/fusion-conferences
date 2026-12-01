"""Source adapters. Importing this package registers all built-in adapters."""

from confagg.sources import html, indico  # noqa: F401  (register adapters)
from confagg.sources.base import Context, SourceResult, get_collector, register

__all__ = ["Context", "SourceResult", "get_collector", "register"]
