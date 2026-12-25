# shortpy

CLI and dependency-free Python client for [py.tn](https://py.tn) and self-hosted servers. Licensed under MIT.

```python
from shortpy import Client

link = Client("http://localhost:8000", token="...").shorten("https://example.com")
print(link["short_url"])
```
