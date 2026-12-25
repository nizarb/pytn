"""Python client for py.tn short links."""

from .client import Client, ShortpyError, shorten

__version__ = "0.1.0"
__all__ = ["Client", "ShortpyError", "shorten"]
