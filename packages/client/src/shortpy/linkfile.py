"""Reads the YAML file used by `shortpy sync`."""

from .client import ShortpyError


def read_links(path: str) -> dict[str, str]:
    try:
        import yaml
    except ImportError as exc:
        raise ShortpyError("sync needs PyYAML: pip install 'shortpy[sync]'") from exc

    # BaseLoader keeps every value a string, so slugs like `on` or `2024` work.
    class Loader(yaml.BaseLoader):
        def construct_mapping(self, node, deep=False):  # type: ignore[no-untyped-def]
            keys = [self.construct_object(key, deep=True) for key, _ in node.value]
            repeated = sorted({str(key) for key in keys if keys.count(key) > 1})
            if repeated:
                raise ShortpyError(f"{path}: listed more than once: {', '.join(repeated)}")
            return super().construct_mapping(node, deep)

    try:
        with open(path, encoding="utf-8") as file:
            data = yaml.load(file, Loader)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ShortpyError(f"could not read {path}: {exc}") from exc
    if not isinstance(data, dict) or list(data) != ["links"]:
        raise ShortpyError(f"{path}: expected a single top-level 'links' key")
    links = data["links"] or {}
    if not isinstance(links, dict) or not all(isinstance(url, str) for url in links.values()):
        raise ShortpyError(f"{path}: 'links' must map each slug to a URL")
    return links
