"""Command line for running and administering a server."""

import argparse
import sys

import uvicorn

from . import __version__
from .config import Settings
from .store import Conflict, Store


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shortpy-server")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="run the server")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    token = commands.add_parser("token", help="manage API tokens")
    actions = token.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create", help="create a token and print it once")
    create.add_argument("name")
    create.add_argument("--scope", choices=("read", "write"), default="write")
    actions.add_parser("list", help="list tokens")
    revoke = actions.add_parser("revoke", help="revoke a token")
    revoke.add_argument("name")

    args = parser.parse_args(argv)
    if args.command == "serve":
        uvicorn.run("shortpy_server.app:create_app", factory=True, host=args.host, port=args.port)
        return 0

    store = Store(Settings.from_env().db_path)
    if args.action == "create":
        try:
            print(store.create_token(args.name, args.scope))
        except Conflict:
            print(f"error: a token named '{args.name}' already exists", file=sys.stderr)
            return 1
    elif args.action == "list":
        for item in store.list_tokens():
            print(f"{item['name']}\t{item['scope']}\t{item['created_at']}")
    elif not store.revoke_token(args.name):
        print(f"error: no token named '{args.name}'", file=sys.stderr)
        return 1
    return 0
