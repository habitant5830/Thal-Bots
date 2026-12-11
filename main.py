
import sys

from publishers import lemmy, mastodon, telegram


def main():
    if len(sys.argv) < 2:
        print(
            "Usage:\n"
            "  python main.py mastodon\n"
            "  python main.py lemmy dry-run\n"
            "  python main.py lemmy reserve\n"
            "  python main.py lemmy publish\n"
            "  python main.py telegram\n"
        )
        raise SystemExit(1)

    platform = sys.argv[1].lower()

    if platform == "mastodon":
        if len(sys.argv) != 2:
            raise SystemExit(
                "Usage: python main.py mastodon"
            )

        mastodon.run()

    elif platform == "lemmy":
        if len(sys.argv) != 3:
            raise SystemExit(
                "Usage: python main.py lemmy "
                "{dry-run|reserve|publish}"
            )

        command = sys.argv[2].lower()

        if command not in {"dry-run", "reserve", "publish"}:
            raise SystemExit(
                "Invalid Lemmy command. "
                "Use dry-run, reserve, or publish."
            )

        lemmy.run(command)

    elif platform == "telegram":
        if len(sys.argv) != 2:
            raise SystemExit(
                "Usage: python main.py telegram"
            )

        telegram.run()

    else:
        raise SystemExit(
            "Unknown publisher. Choose mastodon, lemmy, or telegram."
        )


if __name__ == "__main__":
    main()
