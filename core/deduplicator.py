from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

def normalize_url(url):
    if not url:
        return ""

    parts = urlsplit(url.strip())

    tracking_params = {
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
    }

    query_params = [
        (key, value)
        for key, value in parse_qsl(
            parts.query,
            keep_blank_values=True
        )
        if key.lower() not in tracking_params
        and not key.lower().startswith("utm_")
    ]

    query_params.sort()

    return urlunsplit((
        parts.scheme.lower(),
        parts.netloc.lower(),
        parts.path.rstrip("/") or "/",
        urlencode(query_params),
        ""
    ))

def remove_duplicates(articles):
    """Remove duplicate articles while preserving their original order."""
    seen = set()
    unique_articles = []

    for article in articles:
        normalized = normalize_url(article.url)

        if not normalized or normalized in seen:
            continue

        seen.add(normalized)
        unique_articles.append(article)

    return unique_articles