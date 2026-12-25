# pytn-cli

Create and manage short links on [py.tn](https://py.tn), or on your own server, from the command
line or Python. It has no required dependencies.

```bash
pip install pytn-cli
```

Create an API token at [py.tn/app](https://py.tn/app) (accounts are by invitation for now), then:

```bash
export PYTN_TOKEN=sp_...
pytn shorten https://example.com/a/long/path --slug demo
pytn set demo https://example.com/new
pytn list
pytn delete demo
```

```python
from pytn_cli import shorten

print(shorten("https://example.com/a/long/path"))
```

For your own server, set `PYTN_URL` to its address. You can run one with
[pytn-server](https://pypi.org/project/pytn-server/).

## Keep links in a file

```yaml
# links.yaml
links:
  docs: https://example.com/docs
  chat: https://example.com/community
```

```bash
pip install "pytn-cli[sync]"
pytn sync links.yaml --dry-run
pytn sync links.yaml
```

There's also a [GitHub Action](https://github.com/nizarb/pytn#links-as-code) that syncs on every push.

MIT licensed. Not affiliated with the Python Software Foundation or PyPI.
