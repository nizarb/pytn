"""Settings, read from environment variables."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    base_url: str = "http://localhost:8000"
    db_path: str = "pytn.db"
    admin_token: str | None = None
    abuse_contact: str | None = None
    # Where to ask for a reserved brand name. The abuse contact if not set.
    brand_contact: str | None = None
    # Markdown files to show at /privacy and /terms.
    privacy_file: str = ""
    terms_file: str = ""
    # Requests per minute for each client address. 0 turns a limit off.
    rate_redirects: int = 300
    rate_packages: int = 60
    rate_api: int = 300
    # Hosted accounts are on when the GitHub or SMTP settings are present.
    github_client_id: str = ""
    github_client_secret: str = ""
    smtp_host: str = ""
    smtp_port: int = 587  # STARTTLS, or TLS from the start on 465
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = ""
    # Who can create an account: "invite" or "open".
    signups: str = "invite"
    # Billing is on when the Paddle settings are present.
    paddle_client_token: str = ""
    paddle_price_id: str = ""
    paddle_webhook_secret: str = ""
    paddle_portal_url: str = ""

    def __post_init__(self) -> None:
        github = [self.github_client_id, self.github_client_secret]
        smtp = [self.smtp_host, self.smtp_user, self.smtp_password, self.mail_from]
        paddle = [
            self.paddle_client_token,
            self.paddle_price_id,
            self.paddle_webhook_secret,
            self.paddle_portal_url,
        ]
        for name, group in (
            ("PYTN_GITHUB_*", github),
            ("PYTN_SMTP_* and PYTN_MAIL_FROM", smtp),
            ("PYTN_PADDLE_*", paddle),
        ):
            if any(group) and not all(group):
                raise ValueError(f"set all of the {name} settings, or none of them")
        if self.signups not in ("invite", "open"):
            raise ValueError("PYTN_SIGNUPS must be 'invite' or 'open'")
        if any(paddle) and not self.accounts_enabled:
            raise ValueError("billing needs accounts, so set up GitHub or email sign-in too")
        if self.paddle_portal_url and not self.paddle_portal_url.startswith("https://"):
            raise ValueError("PYTN_PADDLE_PORTAL_URL must start with https://")

    @property
    def accounts_enabled(self) -> bool:
        return self.github_enabled or self.email_enabled

    @property
    def github_enabled(self) -> bool:
        return bool(self.github_client_id)

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_host)

    @property
    def billing_enabled(self) -> bool:
        return bool(self.paddle_client_token)

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            base_url=os.environ.get("PYTN_BASE_URL", cls.base_url).rstrip("/"),
            db_path=os.environ.get("PYTN_DB", cls.db_path),
            admin_token=os.environ.get("PYTN_ADMIN_TOKEN") or None,
            abuse_contact=os.environ.get("PYTN_ABUSE_CONTACT") or None,
            brand_contact=os.environ.get("PYTN_BRAND_CONTACT") or None,
            privacy_file=os.environ.get("PYTN_PRIVACY_FILE", ""),
            terms_file=os.environ.get("PYTN_TERMS_FILE", ""),
            rate_redirects=int(os.environ.get("PYTN_RATE_REDIRECTS", cls.rate_redirects)),
            rate_packages=int(os.environ.get("PYTN_RATE_PACKAGES", cls.rate_packages)),
            rate_api=int(os.environ.get("PYTN_RATE_API", cls.rate_api)),
            github_client_id=os.environ.get("PYTN_GITHUB_CLIENT_ID", ""),
            github_client_secret=os.environ.get("PYTN_GITHUB_CLIENT_SECRET", ""),
            smtp_host=os.environ.get("PYTN_SMTP_HOST", ""),
            smtp_port=int(os.environ.get("PYTN_SMTP_PORT") or cls.smtp_port),
            smtp_user=os.environ.get("PYTN_SMTP_USER", ""),
            smtp_password=os.environ.get("PYTN_SMTP_PASSWORD", ""),
            mail_from=os.environ.get("PYTN_MAIL_FROM", ""),
            signups=os.environ.get("PYTN_SIGNUPS") or cls.signups,
            paddle_client_token=os.environ.get("PYTN_PADDLE_CLIENT_TOKEN", ""),
            paddle_price_id=os.environ.get("PYTN_PADDLE_PRICE_ID", ""),
            paddle_webhook_secret=os.environ.get("PYTN_PADDLE_WEBHOOK_SECRET", ""),
            paddle_portal_url=os.environ.get("PYTN_PADDLE_PORTAL_URL", ""),
        )
