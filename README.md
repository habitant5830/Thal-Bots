# Thal Bots

**Automated publishing. Shared infrastructure. Independent platforms.**

Thal Bots is a collection of automated publishing bots focused on Linux, open-source, and technology news.

It collects articles from curated RSS and Atom feeds, filters duplicates, and publishes relevant updates to supported platforms. Built with Python and SQLite, the project uses shared infrastructure while keeping platform-specific publishing logic independent.

## Overview

Thal Bots is designed for automated operation through GitHub Actions or manual execution.

The architecture separates common feed processing from individual publishers. This keeps shared functionality centralized without coupling platform-specific credentials, publishing rules, or databases.

## Features

- **Shared RSS engine** — Fetches and parses articles from multiple RSS and Atom sources.
- **Duplicate prevention** — Uses SQLite to track previously processed articles.
- **Independent publishers** — Supports Mastodon and Lemmy through separate modules.
- **Hashtag generation** — Combines article topics, RSS tags, and relevant trending hashtags for Mastodon.
- **Publication safeguards** — Supports dry runs, publishing controls, and publication tracking.
- **Reliable feed fetching** — Handles request failures, timeouts, and retries.
- **Persistent storage** — Maintains separate databases for each platform.
- **Automated workflows** — Supports independent GitHub Actions workflows for each publisher.

## Supported Platforms

| Platform | Publisher                | Database      |
| -------- | ------------------------ | ------------- |
| Mastodon | `publishers/mastodon.py` | `mastodon.db` |
| Lemmy    | `publishers/lemmy.py`    | `lemmy.db`    |

Each publisher has its own credentials, processing history, and publishing controls.

## News Sources

The shared feed configuration currently includes:

- [OMG! Ubuntu](https://www.omgubuntu.co.uk/) — Ubuntu and desktop Linux
- [Phoronix](https://www.phoronix.com/) — Linux kernel, hardware, and performance
- [LWN](https://lwn.net/) — Linux development and technical coverage
- [GamingOnLinux](https://www.gamingonlinux.com/) — Linux gaming
- [Arch Linux News](https://archlinux.org/news/) — Arch Linux announcements
- [Debian Bits](https://bits.debian.org/) — Debian news and updates
- [9to5Linux](https://9to5linux.com/) — Linux and open-source news
- [It's FOSS](https://itsfoss.com/) — Linux and open-source coverage
- [DistroWatch](https://distrowatch.com/) — Linux distribution news
- [Fedora Magazine](https://fedoramagazine.org/) — Fedora updates and tutorials
- [KDE Planet](https://planet.kde.org/) — KDE community news
- [This Week in GNOME](https://thisweek.gnome.org/) — GNOME development updates
- [Linux Mint Blog](https://blog.linuxmint.com/) — Linux Mint announcements

Feed sources are maintained in `core/feeds.py`.

## Project Structure

```text
.
├── core/
│   ├── articles.py
│   ├── database.py
│   ├── deduplicator.py
│   ├── feeds.py
│   ├── fetcher.py
│   └── filter.py
├── publishers/
│   ├── mastodon.py
│   └── lemmy.py
├── migrations/
│   └── migrate_databases.py
├── tests/
├── .github/
│   └── workflows/
│       ├── mastodon.yml
│       └── lemmy.yml
├── main.py
├── requirements.txt
└── README.md
```

## Execution

Run commands from the project directory with the required dependencies installed.

**Mastodon**

```bash
python main.py mastodon
```

**Lemmy**

```bash
# Test without publishing
python main.py lemmy dry-run

# Reserve eligible articles
python main.py lemmy reserve

# Publish reserved articles
python main.py lemmy publish
```

Lemmy uses a staged reservation and publication process to reduce duplicate-publication risks during automated execution.

## Configuration

Credentials are supplied through environment variables.

**Mastodon**

- `MASTODON_INSTANCE`
- `MASTODON_TOKEN`
- `MASTODON_DRY_RUN`
- `MASTODON_ALLOW_PUBLISH`

**Lemmy**

- `LEMMY_INSTANCE`
- `JWT_TOKEN`
- `COMMUNITY_ID`
- `DRY_RUN`
- `ALLOW_PUBLISH`

For GitHub Actions, configure credentials as repository secrets and publishing switches as repository variables:

- `MASTODON_PUBLISH_ENABLED`
- `LEMMY_PUBLISH_ENABLED`

The private state repository also requires the `STATE_REPO_TOKEN` repository secret.

Publishing remains disabled unless its corresponding publishing variable is explicitly set to `true`.

For local development, use a `.env` file where supported. Never commit credentials or access tokens.

## Database Persistence

Mastodon and Lemmy use separate SQLite databases to maintain publishing history, reservations, and deduplication records.

Database files are stored in the private `Thal-Bot-State` repository and restored automatically by GitHub Actions before each run.

After execution, database changes are validated and saved back to the private repository.

Database files and publishing credentials are not intended to be exposed in this public repository.

## Testing

Run the test suite with:

```bash
python -m unittest tests.test_database tests.test_core tests.test_mastodon tests.test_lemmy -v
```

The tests cover shared functionality, database operations, and platform-specific publishing behavior.

## Technology

- Python 3
- RSS and Atom
- SQLite
- Mastodon REST API
- Lemmy API
- GitHub Actions
