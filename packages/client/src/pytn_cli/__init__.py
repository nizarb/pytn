"""Python client for py.tn short links."""

from .client import Client, PytnError, shorten

__version__ = "0.1.1"
__all__ = ["Client", "PytnError", "shorten"]
