from dataclasses import dataclass, field

@dataclass
class Article:
    title: str
    url: str
    published: str
    summary: str
    source: str
    tags: list[str] = field(default_factory=list)
