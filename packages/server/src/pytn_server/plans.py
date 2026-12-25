"""What each hosted plan allows. Self-hosted servers without accounts have no limits."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    name: str
    max_links: int
    max_tokens: int
    api_per_minute: int


FREE = Plan("Free", max_links=100, max_tokens=3, api_per_minute=60)
PRO = Plan("Pro", max_links=10_000, max_tokens=25, api_per_minute=300)
