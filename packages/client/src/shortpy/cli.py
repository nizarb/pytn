import argparse
import sys

from . import __version__
from .client import Client, ShortpyError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="shortpy", description="Set SHORTPY_TOKEN to authenticate."
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--server", help="server address (default: $SHORTPY_URL)")
    commands = parser.add_subparsers(dest="command", required=True)

    shorten = commands.add_parser("shorten", help="create a short link")
    shorten.add_argument("url")
    shorten.add_argument("--slug", help="custom slug (default: random)")
    put = commands.add_parser("set", help="create a link or change where it points")
    put.add_argument("slug")
    put.add_argument("url")
    listing = commands.add_parser("list", help="list links, newest first")
    listing.add_argument("--limit", type=int, default=100)
    delete = commands.add_parser("delete", help="delete a link")
    delete.add_argument("slug")

    args = parser.parse_args(argv)
    client = Client(args.server)
    try:
        if args.command == "shorten":
            print(client.shorten(args.url, args.slug)["short_url"])
        elif args.command == "set":
            print(client.put(args.slug, args.url)["short_url"])
        elif args.command == "list":
            for link in client.list(args.limit):
                print(f"{link['short_url']}\t{link['clicks']}\t{link['url']}")
        else:
            client.delete(args.slug)
    except ShortpyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
