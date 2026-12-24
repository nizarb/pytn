# shortpy

Self-hosted short links for developers, with an API, a CLI and smart links to Python packages.

> Early development. Not published to PyPI yet.

## Package links

These need no account or setup. Destinations come from the package's PyPI metadata.

| Path | Goes to |
|---|---|
| `/p/fastapi` | PyPI page |
| `/p/fastapi/docs` | Documentation |
| `/p/fastapi/source` | Source code |
| `/p/fastapi/changelog` | Changelog |
| `/p/fastapi/issues` | Issue tracker |
| `/p/fastapi/home` | Homepage |

A package that doesn't list a link on PyPI returns a 404 for it.

## Run a server

With Docker:

```bash
docker compose up -d --build
docker compose exec shortpy shortpy-server token create me
```

From source, with Python 3.10 or later:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
shortpy-server token create me
shortpy-server serve
```

The token is shown once. API docs are at <http://localhost:8000/api/docs>.

| Variable | Default | Purpose |
|---|---|---|
| `SHORTPY_BASE_URL` | `http://localhost:8000` | Public address used in short links |
| `SHORTPY_DB` | `shortpy.db` | SQLite file (`/data/shortpy.db` in Docker) |
| `SHORTPY_ADMIN_TOKEN` | none | Optional fixed token with write access |

For a public server, put it behind a reverse proxy that handles HTTPS and rate limiting.

## Create links

```bash
export SHORTPY_URL=http://localhost:8000 SHORTPY_TOKEN=sp_...
shortpy shorten https://example.com/a/long/path --slug demo
shortpy set demo https://example.com/new
shortpy list
shortpy delete demo
```

```python
from shortpy import shorten

print(shorten("https://example.com/a/long/path"))
```

## Development

```bash
ruff check . && pytest
```

## License

The server (`packages/server`) is AGPL-3.0-only. The CLI and client (`packages/client`) are MIT.

shortpy is not affiliated with the Python Software Foundation or PyPI.
