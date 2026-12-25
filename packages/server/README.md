# shortpy-server

The server behind [py.tn](https://py.tn), to run on your own domain: short links with an API, plus
links to any Python package's docs, source or changelog, such as `/p/fastapi/docs`.

```bash
pip install shortpy-server
shortpy-server token create me
shortpy-server serve
```

Open <http://localhost:8000>. The token is shown once. Links are stored in `shortpy.db` in the
current folder.

| Variable | Default | Purpose |
|---|---|---|
| `SHORTPY_BASE_URL` | `http://localhost:8000` | Public address used in short links |
| `SHORTPY_DB` | `shortpy.db` | SQLite file |
| `SHORTPY_ADMIN_TOKEN` | none | Optional fixed token with write access |

Read [Running a public server](https://github.com/nizarb/pytn/blob/main/docs/public-server.md)
before opening it to others. It covers HTTPS, blocklists, rate limits and accounts. To create links
from the command line or Python, use [shortpy](https://pypi.org/project/shortpy/).

AGPL-3.0 licensed. Not affiliated with the Python Software Foundation or PyPI.
