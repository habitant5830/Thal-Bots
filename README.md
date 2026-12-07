# Thal Linux — Mastodon RSS Bot

An automated RSS-to-Mastodon bot for sharing Linux, open-source, and technology news.

Thal Linux collects articles from selected RSS feeds, filters duplicates, identifies relevant hashtags, and publishes updates to Mastodon through automated workflows.

## 📖 Overview

This project automates Linux and open-source news publishing on Mastodon. It brings together multiple independent news sources into one automated publishing workflow, reducing the need for manual monitoring and posting.

Built with Python, SQLite, and the Mastodon API, the bot is designed for unattended operation through GitHub Actions.

## ⚙️ Features

- **RSS monitoring** — Collects articles from configured news sources.
- **Duplicate prevention** — SQLite-based tracking prevents previously processed articles from being published again.
- **Automatic publishing** — Formats article titles, links, and hashtags into Mastodon posts.
- **Topic detection** — Identifies relevant subjects and assigns appropriate hashtags.
- **Trending hashtags** — Retrieves trending tags from the configured Mastodon instance and checks their relevance to articles.
- **Automated execution** — Supports GitHub Actions and external scheduling.
- **Error handling** — Includes request handling, retries, and logging for more reliable operation.

## 📰 Sources

The bot currently monitors:

| Source                                          | Focus                                    |
| ----------------------------------------------- | ---------------------------------------- |
| [OMG! Ubuntu](https://www.omgubuntu.co.uk/)     | Ubuntu and desktop Linux                 |
| [Phoronix](https://www.phoronix.com/)           | Linux kernel, hardware, and performance  |
| [LWN](https://lwn.net/)                         | Linux development and technical coverage |
| [GamingOnLinux](https://www.gamingonlinux.com/) | Linux gaming                             |
| [Arch Linux News](https://archlinux.org/news/)  | Arch Linux announcements                 |
| [Debian Bits](https://bits.debian.org/)         | Debian news and updates                  |

## 🔄 Workflow

1. Retrieve trending hashtags from the configured Mastodon instance.
2. Fetch and parse configured RSS feeds.
3. Identify new articles and filter previously processed entries.
4. Generate post content with relevant hashtags.
5. Publish eligible articles to Mastodon.
6. Record processing and delivery information in SQLite.

## 🧰 Technology

- Python 3
- RSS / Atom
- SQLite
- Mastodon REST API
- GitHub Actions

## 🚀 Configuration

The project requires a Mastodon instance, an application access token, and the environment variables defined by the application.

Feed sources, publishing behavior, hashtag rules, and execution settings can be customized in the project configuration and source code.

Credentials should be stored securely as GitHub Actions repository secrets or supplied through local environment variables. Never commit access tokens or other sensitive credentials.

## 💾 Database

SQLite maintains article-processing and publishing records to support duplicate prevention and delivery tracking.

For scheduled GitHub Actions runs, database persistence must be configured separately if records need to be retained between workflow executions.

## 📄 License

See [LICENSE](LICENSE) for licensing information.
