# shortpy

Create and manage short links on [py.tn](https://py.tn), or on your own server, from the command
line or Python. It has no required dependencies.

```bash
pip install shortpy
```

Create an API token at [py.tn/app](https://py.tn/app) (accounts are by invitation for now), then:

```bash
export SHORTPY_TOKEN=sp_...
shortpy shorten https://example.com/a/long/path --slug demo
shortpy set demo https://example.com/new
shortpy list
shortpy delete demo
```

```python
from shortpy import shorten

print(shorten("https://example.com/a/long/path"))
```

For your own server, set `SHORTPY_URL` to its address. You can run one with
[shortpy-server](https://pypi.org/project/shortpy-server/).

## Keep links in a file

```yaml
# links.yaml
links:
  docs: https://example.com/docs
  chat: https://example.com/community
```

```bash
pip install "shortpy[sync]"
shortpy sync links.yaml --dry-run
shortpy sync links.yaml
```

There's also a [GitHub Action](https://github.com/nizarb/pytn#links-as-code) that syncs on every push.

MIT licensed. Not affiliated with the Python Software Foundation or PyPI.
