"""HTML pages: shared settings, assets and headers."""

import hashlib
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import Settings

HERE = Path(__file__).parent
REPOSITORY = "https://github.com/nizarb/pytn"
CSP = (
    "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
    "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)

# Swagger UI sets styles from its script, embeds its icons and calls the API.
DOCS_CSP = (
    "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
    "img-src 'self' data:; connect-src 'self'; form-action 'self'; base-uri 'none'; "
    "frame-ancestors 'none'"
)


class Assets(StaticFiles):
    """Files that browsers can keep, because their address changes with their content."""

    def file_response(self, *args: object, **kwargs: object) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


class Pages:
    def __init__(self, settings: Settings) -> None:
        # Slugs start with a letter or digit, so /-/ can't clash with a link.
        self.assets = Assets(directory=HERE / "static")
        digest = hashlib.sha256()
        for file in sorted((HERE / "static").iterdir()):
            digest.update(file.read_bytes())
        # The site goes by its own address, so each server has its own name.
        self.site = urlsplit(settings.base_url).netloc
        self._templates = Jinja2Templates(HERE / "templates")
        self._templates.env.globals.update(
            site=self.site,
            base_url=settings.base_url,
            version=digest.hexdigest()[:10],
            accounts=settings.accounts_enabled,
            github=settings.github_enabled,
            email=settings.email_enabled,
            invite_only=settings.signups == "invite",
            abuse_contact=settings.abuse_contact,
            repository=REPOSITORY,
        )

    def render(
        self,
        request: Request,
        name: str,
        context: dict | None = None,
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> Response:
        return self._templates.TemplateResponse(
            request,
            name,
            context or {},
            status_code=status,
            headers={"Content-Security-Policy": CSP, **(headers or {})},
        )
