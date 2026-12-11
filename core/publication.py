
import logging

from core.articles import normalize_title
from core.database import (
    create_publication_attempt,
    complete_publication,
    release_publication_attempt,
    update_publication_attempt,
)
from core.deduplicator import normalize_url


def reserve_article(platform, article, run_id):
    """Reserve an article and return its canonical URL and normalized title."""

    canonical_url = normalize_url(article.url)

    if not canonical_url:
        return None

    normalized_title = normalize_title(article.title or "")

    reserved = create_publication_attempt(
        platform,
        canonical_url,
        normalized_title,
        article.source or "",
        run_id,
        article.title or "Untitled article",
    )

    if not reserved:
        logging.debug(
            "Article already processed or reserved: %s",
            canonical_url,
        )
        return None

    logging.debug("Reserved article: %s", canonical_url)

    return canonical_url, normalized_title


def record_publication_result(
    platform,
    canonical_url,
    normalized_title,
    run_id,
    result,
):
    """
    Record the result of a publication attempt.

    True  = confirmed success.
    False = definite rejection; release reservation.
    None  = uncertain outcome; retain reservation.
    """

    if result is True:
        complete_publication(
            platform,
            canonical_url,
            normalized_title,
            run_id,
        )

        logging.info("Published: %s", canonical_url)
        return "posted"

    if result is False:
        release_publication_attempt(
            platform,
            canonical_url,
            run_id,
        )

        logging.warning(
            "Reservation released after API rejection: %s",
            canonical_url,
        )
        return "rejected"

    update_publication_attempt(
        platform,
        canonical_url,
        run_id,
        "uncertain",
    )

    logging.warning(
        "Publication outcome uncertain; automatic retry prohibited: %s",
        canonical_url,
    )

    return "uncertain"
