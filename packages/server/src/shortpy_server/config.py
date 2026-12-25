"""Settings, read from environment variables."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    base_url: str = "http://localhost:8000"
    db_path: str = "shortpy.db"
    admin_token: str | None = None
    abuse_contact: str | None = None
    # Requests per minute for each client address. 0 turns a limit off.
    rate_redirects: int = 300
    rate_packages: int = 60
    rate_api: int = 300
    # Hosted accounts are on when the GitHub settings are present.
    github_client_id: str = ""
    github_client_secret: str = ""
    # Who can create an account: "invite" or "open".
    signups: str = "invite"
    # Billing is on when the Paddle settings are present.
    paddle_client_token: str = ""
    paddle_price_id: str = ""
    paddle_webhook_secret: str = ""
    paddle_portal_url: str = ""

    def __post_init__(self) -> None:
        github = [self.github_client_id, self.github_client_secret]
        paddle = [
            self.paddle_client_token,
            self.paddle_price_id,
            self.paddle_webhook_secret,
            self.paddle_portal_url,
        ]
        for name, group in (("SHORTPY_GITHUB_", github), ("SHORTPY_PADDLE_", paddle)):
            if any(group) and not all(group):
                raise ValueError(f"set all of the {name}* settings, or none of them")
        if self.signups not in ("invite", "open"):
            raise ValueError("SHORTPY_SIGNUPS must be 'invite' or 'open'")
        if any(paddle) and not all(github):
            raise ValueError("billing needs accounts, so set the SHORTPY_GITHUB_* settings too")
        if self.paddle_portal_url and not self.paddle_portal_url.startswith("https://"):
            raise ValueError("SHORTPY_PADDLE_PORTAL_URL must start with https://")

    @property
    def accounts_enabled(self) -> bool:
        return bool(self.github_client_id)

    @property
    def billing_enabled(self) -> bool:
        return bool(self.paddle_client_token)

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            base_url=os.environ.get("SHORTPY_BASE_URL", cls.base_url).rstrip("/"),
            db_path=os.environ.get("SHORTPY_DB", cls.db_path),
            admin_token=os.environ.get("SHORTPY_ADMIN_TOKEN") or None,
            abuse_contact=os.environ.get("SHORTPY_ABUSE_CONTACT") or None,
            rate_redirects=int(os.environ.get("SHORTPY_RATE_REDIRECTS", cls.rate_redirects)),
            rate_packages=int(os.environ.get("SHORTPY_RATE_PACKAGES", cls.rate_packages)),
            rate_api=int(os.environ.get("SHORTPY_RATE_API", cls.rate_api)),
            github_client_id=os.environ.get("SHORTPY_GITHUB_CLIENT_ID", ""),
            github_client_secret=os.environ.get("SHORTPY_GITHUB_CLIENT_SECRET", ""),
            signups=os.environ.get("SHORTPY_SIGNUPS") or cls.signups,
            paddle_client_token=os.environ.get("SHORTPY_PADDLE_CLIENT_TOKEN", ""),
            paddle_price_id=os.environ.get("SHORTPY_PADDLE_PRICE_ID", ""),
            paddle_webhook_secret=os.environ.get("SHORTPY_PADDLE_WEBHOOK_SECRET", ""),
            paddle_portal_url=os.environ.get("SHORTPY_PADDLE_PORTAL_URL", ""),
        )
