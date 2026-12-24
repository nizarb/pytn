# shortpy

CLI and dependency-free Python client for a shortpy server. Licensed under MIT.

```python
from shortpy import Client

link = Client("http://localhost:8000", token="...").shorten("https://example.com")
print(link["short_url"])
```
