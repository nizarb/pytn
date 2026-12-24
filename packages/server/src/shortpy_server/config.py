"""Settings, read from environment variables."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    base_url: str = "http://localhost:8000"
    db_path: str = "shortpy.db"
    admin_token: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            base_url=os.environ.get("SHORTPY_BASE_URL", cls.base_url).rstrip("/"),
            db_path=os.environ.get("SHORTPY_DB", cls.db_path),
            admin_token=os.environ.get("SHORTPY_ADMIN_TOKEN") or None,
        )
