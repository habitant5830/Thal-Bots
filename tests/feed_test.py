from core.fetcher import fetch_all_feeds
from core.deduplicator import remove_duplicates
from core.filter import filter_recent_articles


def main():
    print("Fetching RSS feeds...\n")
    articles = fetch_all_feeds()

    print("\nRemoving duplicates...")
    unique_articles = remove_duplicates(articles)

    print("\nFiltering recent articles...")
    recent_articles = filter_recent_articles(unique_articles)

    print("\n========== PIPELINE SUMMARY ==========")
    print(f"Fetched:            {len(articles)}")
    print(f"After deduplication: {len(unique_articles)}")
    print(f"Recent articles:    {len(recent_articles)}")

    print("\n========== RECENT ARTICLES ==========")

    for article in recent_articles[:10]:
        print(f"\n{article.title}")
        print(article.url)
        print(f"Source: {article.source}")

    print("\nNo articles were published.")


if __name__ == "__main__":
    main()