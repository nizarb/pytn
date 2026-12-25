# py.tn

Open-source short links for Python developers, with an API, a CLI and smart links to Python
packages. Use it at [py.tn](https://py.tn) or run it on your own domain.

py.tn is the product. Its Python packages are named `shortpy` (CLI and client) and `shortpy-server`.

> Early development. The packages aren't on PyPI yet.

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

Docker Compose also reads these from a `.env` file. For a public server, put it behind an HTTPS
reverse proxy and read [Running a public server](docs/public-server.md).

## Create links

Install the `shortpy` package:

```bash
pip install "shortpy[sync] @ git+https://github.com/nizarb/pytn#subdirectory=packages/client"
```

```bash
export SHORTPY_TOKEN=sp_...
export SHORTPY_URL=http://localhost:8000  # for your own server; the default is https://py.tn
shortpy shorten https://example.com/a/long/path --slug demo
shortpy set demo https://example.com/new
shortpy list
shortpy delete demo
```

```python
from shortpy import shorten

print(shorten("https://example.com/a/long/path"))
```

## Links as code

Keep links in a YAML file:

```yaml
links:
  docs: https://example.com/docs
  chat: https://example.com/community
```

Sync them with `shortpy sync links.yaml`, or on every push:

```yaml
name: Sync links
on:
  push:
    branches: [main]
    paths: [links.yaml]
jobs:
  sync:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: nizarb/pytn@main
        with:
          server: https://links.example.com
          token: ${{ secrets.SHORTPY_TOKEN }}
```

- A sync applies completely or not at all.
- It only touches links from the same file. If a slug is used elsewhere, the sync stops.
- Links removed from the file are kept until you set `prune: true` (or `--prune`).
- `dry-run: true` (or `--dry-run`) shows the changes without making them.

## Development

```bash
ruff check . && pytest
```

## License

The server (`packages/server`) is AGPL-3.0-only. The CLI and client (`packages/client`) are MIT.

py.tn is not affiliated with the Python Software Foundation or PyPI.
