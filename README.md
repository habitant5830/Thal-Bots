# Thal Bots

**Automated publishing. Shared infrastructure. Independent platforms.**

Thal Bots is a collection of automated publishing bots focused on Linux, open-source, and technology news.

It collects articles from curated RSS and Atom feeds, processes them through a shared pipeline, and publishes updates to Mastodon, Lemmy, and Telegram. Built with Python and SQLite, it combines centralized feed processing with independent platform-specific publishing logic.

## Features

- **Shared RSS pipeline** — Fetches and processes feeds once for all publishers.
- **Multiple platforms** — Supports Mastodon, Lemmy, and Telegram.
- **Duplicate prevention** — Maintains separate SQLite publishing histories for each platform.
- **Independent publishing controls** — Each platform can be enabled or disabled separately.
- **Publication safeguards** — Supports dry runs, reservation tracking, and uncertain-outcome handling.
- **Persistent state** — Stores platform databases in a separate private GitHub repository.
- **Automated execution** — Uses a unified GitHub Actions workflow.

## Supported Platforms

| Platform | Publisher                | Database      |
| -------- | ------------------------ | ------------- |
| Mastodon | `publishers/mastodon.py` | `mastodon.db` |
| Lemmy    | `publishers/lemmy.py`    | `lemmy.db`    |
| Telegram | `publishers/telegram.py` | `telegram.db` |

Each publisher maintains its own processing history, credentials, formatting, and publishing controls.

## Architecture

The project uses one shared collection pipeline and one GitHub Actions workflow.

1. RSS and Atom feeds are fetched once.
2. Articles are filtered and deduplicated.
3. The shared collection is passed to each publisher.
4. Each platform applies its own publishing rules and database history.
5. Database state is persisted to the private state repository.

Lemmy uses a staged reservation and publication process. Reservations are saved before publication to reduce duplicate-posting risks.

## News Sources

Feed sources are maintained in `core/feeds.py` and include:

- [OMG! Ubuntu](https://www.omgubuntu.co.uk/)
- [Phoronix](https://www.phoronix.com/)
- [LWN](https://lwn.net/)
- [GamingOnLinux](https://www.gamingonlinux.com/)
- [Arch Linux News](https://archlinux.org/news/)
- [Debian Bits](https://bits.debian.org/)
- [9to5Linux](https://9to5linux.com/)
- [It's FOSS](https://itsfoss.com/)
- [DistroWatch](https://distrowatch.com/)
- [Fedora Magazine](https://fedoramagazine.org/)
- [KDE Planet](https://planet.kde.org/)
- [This Week in GNOME](https://thisweek.gnome.org/)
- [Linux Mint Blog](https://blog.linuxmint.com/)

## Project Structure

```text
.
├── .github/
│   └── workflows/
│       └── thal_bots.yml
├── core/
│   ├── articles.py
│   ├── database.py
│   ├── deduplicator.py
│   ├── feeds.py
│   ├── fetcher.py
│   ├── filter.py
│   ├── pipeline.py
│   └── publication.py
├── migrations/
│   └── migrate_databases.py
├── publishers/
│   ├── lemmy.py
│   ├── mastodon.py
│   └── telegram.py
├── tests/
├── main.py
├── requirements.txt
└── README.md
```

## Configuration

Credentials are configured as GitHub repository secrets.

| Secret               | Purpose                                       |
| -------------------- | --------------------------------------------- |
| `MASTODON_INSTANCE`  | Mastodon instance URL                         |
| `MASTODON_TOKEN`     | Mastodon access token                         |
| `LEMMY_INSTANCE`     | Lemmy instance URL                            |
| `JWT_TOKEN`          | Lemmy authentication token                    |
| `COMMUNITY_ID`       | Target Lemmy community                        |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token                            |
| `TELEGRAM_CHAT_ID`   | Target Telegram chat                          |
| `STATE_REPO_TOKEN`   | Access token for the private state repository |

Publishing is controlled through GitHub repository variables:

- `MASTODON_PUBLISH_ENABLED`
- `LEMMY_PUBLISH_ENABLED`
- `TELEGRAM_PUBLISH_ENABLED`

Set a platform's variable to `true` to enable publishing. Otherwise, that publisher runs in dry-run mode.

## Database Persistence

Each platform uses an independent SQLite database.

Database files are stored in the private `Thal-Bot-State` repository rather than this project repository.

The unified workflow restores databases before execution, validates and saves reservations before Lemmy publication, and saves the final database state afterward.

## Execution

The unified runner accepts two commands:

```bash
python main.py prepare
python main.py publish
```

`prepare` collects feeds and prepares the publishers. `publish` handles Lemmy's reserved publication stage.

The GitHub Actions workflow coordinates both stages and database persistence.

## Testing

Run the test suite with:

```bash
pytest -q
```

## Technology

- Python
- RSS and Atom
- SQLite
- Mastodon REST API
- Lemmy API
- Telegram Bot API
- GitHub Actions
