"""Paddle webhooks: signature checks and subscription events."""

import hashlib
import hmac
import re
import time
from dataclasses import dataclass

# past_due keeps access while Paddle retries the payment.
PAID_STATUSES = {"active", "trialing", "past_due"}
TOLERANCE_SECONDS = 30


@dataclass(frozen=True)
class SubscriptionEvent:
    subscription_id: str
    account_id: int | None
    paid: bool
    occurred_at: str


def verify_signature(header: str, body: bytes, secret: str) -> bool:
    fields = [part.partition("=") for part in header.split(";")]
    timestamps = [value for key, _, value in fields if key == "ts"]
    # There can be several signatures while a secret is being rotated.
    signatures = [value for key, _, value in fields if key == "h1"]
    if len(timestamps) != 1 or not re.fullmatch(r"[0-9]{1,12}", timestamps[0]):
        return False
    if abs(time.time() - int(timestamps[0])) > TOLERANCE_SECONDS:
        return False
    expected = hmac.new(secret.encode(), timestamps[0].encode() + b":" + body, hashlib.sha256)
    return any(
        hmac.compare_digest(expected.hexdigest().encode(), signature.encode())
        for signature in signatures
    )


def _sortable_time(value: str) -> str:
    """Pad fractional seconds so that UTC timestamps compare correctly as text."""
    match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z", value)
    if not match:
        raise ValueError("unexpected occurred_at format")
    return f"{match[1]}.{(match[2] or '').ljust(9, '0')}"


def parse_event(event: dict, price_id: str) -> SubscriptionEvent | None:
    """Read a subscription event. Returns None for other events."""
    if not event["event_type"].startswith("subscription."):
        return None
    data = event["data"]
    account_id = str((data.get("custom_data") or {}).get("account_id", ""))
    has_price = any(item["price"]["id"] == price_id for item in data["items"])
    return SubscriptionEvent(
        subscription_id=data["id"],
        account_id=int(account_id) if re.fullmatch(r"[0-9]{1,15}", account_id) else None,
        paid=has_price and data["status"] in PAID_STATUSES,
        occurred_at=_sortable_time(event["occurred_at"]),
    )
