
import re
import unicodedata
from dataclasses import dataclass, field


@dataclass
class Article:
    title: str
    url: str
    published: str
    summary: str
    source: str
    tags: list[str] = field(default_factory=list)


def normalize_title(title):
    """Normalize article titles for consistent duplicate detection."""
    title = unicodedata.normalize("NFKC", title or "")
    title = title.casefold()
    title = re.sub(r"[^\w\s]", " ", title)

    return " ".join(title.split())
