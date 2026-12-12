
import html
import re
from html.parser import HTMLParser
from urllib.parse import urlparse


MAX_SUMMARY_LENGTH = 300

KNOWN_TAGS = {
    "a", "abbr", "address", "article", "aside", "b", "blockquote",
    "br", "caption", "code", "dd", "del", "div", "dl", "dt",
    "em", "figcaption", "figure", "footer", "h1", "h2", "h3",
    "h4", "h5", "h6", "header", "hr", "i", "img", "li",
    "main", "ol", "p", "pre", "section", "small", "span",
    "strong", "sub", "sup", "table", "tbody", "td", "th",
    "thead", "tr", "u", "ul",
}

BLOCK_TAGS = {
    "address", "article", "blockquote", "div", "footer",
    "h1", "h2", "h3", "h4", "h5", "h6", "header",
    "li", "ol", "p", "section", "ul",
}

SKIPPED_TAGS = {"script", "style", "noscript"}


class _HTMLTextExtractor(HTMLParser):
    """Extract readable text from RSS HTML descriptions."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIPPED_TAGS:
            self.skip_depth += 1
            return

        if self.skip_depth:
            return

        if tag not in KNOWN_TAGS:
            self.parts.append(self.get_starttag_text())
            return

        if tag == "br":
            self.parts.append("\n")

        elif tag == "li":
            self.parts.append("\n• ")

        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

        elif tag == "img":
            alt = dict(attrs).get("alt", "").strip()

            if alt:
                self.parts.append(alt)

    def handle_endtag(self, tag):
        if tag in SKIPPED_TAGS and self.skip_depth:
            self.skip_depth -= 1
            return

        if self.skip_depth:
            return

        if tag not in KNOWN_TAGS:
            self.parts.append(f"</{tag}>")
            return

        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip_depth:
            self.parts.append(data)

    def get_text(self):
        text = "".join(self.parts)

        lines = [
            re.sub(r"\s+", " ", line).strip()
            for line in text.splitlines()
        ]

        return "\n".join(
            line for line in lines if line
        ).strip()


def extract_plain_text(value):
    """Convert HTML or plain text into readable text."""

    if not value:
        return ""

    parser = _HTMLTextExtractor()

    try:
        parser.feed(str(value))
        parser.close()
        return parser.get_text()

    except Exception:
        fallback = re.sub(r"<[^>]*>", " ", str(value))
        return re.sub(
            r"\s+",
            " ",
            html.unescape(fallback),
        ).strip()


def clean_summary(summary):
    """Clean, shorten, and escape an RSS description."""

    plain_text = extract_plain_text(summary)

    if len(plain_text) > MAX_SUMMARY_LENGTH:
        plain_text = (
            plain_text[:MAX_SUMMARY_LENGTH - 3].rstrip()
            + "..."
        )

    return html.escape(plain_text, quote=False)


def get_source_name(source):
    """Extract a readable hostname from an article source."""

    source = (source or "").strip()

    if not source:
        return "Unknown source"

    hostname = urlparse(source).hostname

    if hostname:
        return hostname.removeprefix("www.")

    return source


def is_valid_article_url(url):
    """Accept only absolute HTTP and HTTPS article URLs."""

    if not url:
        return False

    try:
        parsed = urlparse(url.strip())

        return (
            parsed.scheme.lower() in {"http", "https"}
            and bool(parsed.netloc)
        )

    except ValueError:
        return False


def format_message(article):
    """Format an article as a Telegram HTML message."""

    link = (article.url or "").strip()

    if not is_valid_article_url(link):
        return None

    title = html.escape(
        (article.title or "No title").strip(),
        quote=False,
    )

    source = html.escape(
        get_source_name(article.source),
        quote=False,
    )

    summary = clean_summary(article.summary)

    parts = [
        f"📰 <b>{title}</b>",
        f"📡 <i>{source}</i>",
    ]

    if summary:
        parts.append(summary)

    safe_link = html.escape(link, quote=True)

    parts.append(
        f'🔗 <a href="{safe_link}">Read full article</a>'
    )

    return "\n\n".join(parts)
