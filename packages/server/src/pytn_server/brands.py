"""Names of well-known brands, kept for their owners."""

from pathlib import Path

# Characters that pass for another one, such as in g00gle, paypa1 or a capital I for an l.
LOOKALIKES = str.maketrans("01i35", "olles", "-_")


def brand_key(name: str) -> str:
    """The form in which spellings of the same name are equal."""
    return name.lower().translate(LOOKALIKES)


def _load() -> dict[str, str]:
    lines = Path(__file__).with_name("brands.txt").read_text(encoding="utf-8").splitlines()
    names = [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    return {brand_key(name): name for name in names}


BRANDS = _load()
