"""Command line for running and administering a server."""

import argparse
import re
import sys
from pathlib import Path

import uvicorn

from . import __version__
from .brands import BRANDS
from .config import Settings
from .mail import clean_address
from .store import Conflict, Store
from .validation import SLUG_PATTERN, parse_domain, parse_domain_list


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pytn-server")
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

    link = commands.add_parser("link", help="disable or re-enable a link")
    link.add_argument("action", choices=("disable", "enable"))
    link.add_argument("slug")

    blocklist = commands.add_parser("blocklist", help="manage blocked destinations")
    actions = blocklist.add_subparsers(dest="action", required=True)
    for action, text in (
        ("add", "block a domain and its subdomains"),
        ("remove", "undo add"),
        ("allow", "never block a domain because of an imported list"),
        ("disallow", "undo allow"),
    ):
        command = actions.add_parser(action, help=text)
        command.add_argument("domain")
    actions.add_parser("list", help="list blocked and allowed domains")
    load = actions.add_parser("import", help="load a file with one domain per line")
    load.add_argument("file", help="file to read, or - for standard input")
    load.add_argument("--source", required=True, help="list name; replaces its last import")

    account = commands.add_parser("account", help="manage hosted accounts")
    actions = account.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="list accounts and unused invites")
    for action, text in (
        ("invite", "let someone create an account"),
        ("uninvite", "withdraw an unused invite"),
        ("suspend", "suspend an account and its links"),
        ("unsuspend", "undo suspend"),
    ):
        command = actions.add_parser(action, help=text)
        command.add_argument("login", help="GitHub username or email address")

    brand = commands.add_parser("brand", help="manage brand names kept for their owners")
    actions = brand.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="list changes to the built-in names")
    for action, text in (
        ("grant", "give a name to its owner's account"),
        ("reserve", "keep a name for its owner, taking back any grant"),
        ("release", "let anyone use a name"),
    ):
        command = actions.add_parser(action, help=text)
        command.add_argument("name")
        if action == "grant":
            command.add_argument("login", help="GitHub username or email address")

    args = parser.parse_args(argv)
    if args.command == "serve":
        uvicorn.run("pytn_server.app:create_app", factory=True, host=args.host, port=args.port)
        return 0

    store = Store(Settings.from_env().db_path)
    if args.command == "link":
        if not store.set_disabled(args.slug, args.action == "disable"):
            return fail(f"no link named '{args.slug}'")
        return 0
    if args.command == "account":
        if args.action == "list":
            for item in store.list_accounts():
                plan = "pro" if item["paid"] else "free"
                state = "suspended" if item["suspended"] else "active"
                print(f"{item['login']}\t{plan}\t{state}\t{item['links']} links")
            for login in store.list_invites():
                print(f"{login}\tinvited")
        elif args.action == "invite":
            login = args.login.removeprefix("@")
            username = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", login)
            if not username and not clean_address(login):
                return fail(f"not a GitHub username or email address: {args.login}")
            store.invite(login)
        elif args.action == "uninvite":
            if not store.uninvite(args.login.removeprefix("@")):
                return fail(f"no unused invite for '{args.login}'")
        elif not store.set_suspended(args.login, args.action == "suspend"):
            return fail(f"no account named '{args.login}'")
        return 0
    if args.command == "brand":
        if args.action == "list":
            for item in store.list_brand_changes():
                state = "reserved" if item["reserved"] else "released"
                print(f"{item['name']}\t{item['login'] or state}")
            print(f"# built in: {len(BRANDS)} names")
            return 0
        if not re.fullmatch(SLUG_PATTERN, args.name):
            return fail(f"not a short link name: {args.name}")
        login = args.login.removeprefix("@") if args.action == "grant" else None
        if not store.set_brand(args.name, args.action != "release", login):
            return fail(f"no account named '{args.login}'. Invite them and have them sign in first")
        return 0
    if args.command == "blocklist":
        return run_blocklist(args, store)
    if args.action == "create":
        try:
            print(store.create_token(args.name, args.scope))
        except Conflict:
            return fail(f"a token named '{args.name}' already exists")
    elif args.action == "list":
        for item in store.list_tokens():
            print(f"{item['name']}\t{item['scope']}\t{item['created_at']}")
    elif not store.revoke_token(args.name):
        return fail(f"no token named '{args.name}'")
    return 0


def fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


def run_blocklist(args: argparse.Namespace, store: Store) -> int:
    if args.action == "list":
        manual, imported = store.blocklist_summary()
        for domain in manual:
            print(domain)
        for source, total in imported.items():
            print(f"# {source}: {total} domains")
        for domain in store.list_allowed():
            print(f"# allowed: {domain}")
        return 0
    if args.action == "import":
        if args.source == "manual":
            return fail("'manual' is reserved for domains added by hand")
        try:
            text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return fail(f"could not read {args.file}: {exc}")
        domains = parse_domain_list(text)
        if not domains:
            # Most likely a failed download, so keep the last good import.
            return fail("no domains found, blocklist not changed")
        store.replace_blocklist(args.source, domains)
        print(f"{args.source}: {len(domains)} domains")
        return 0
    try:
        domain = parse_domain(args.domain)
    except ValueError as exc:
        return fail(str(exc))
    if args.action == "add":
        store.block_domain(domain)
    elif args.action == "allow":
        store.allow_domain(domain)
    elif args.action == "disallow":
        if not store.disallow_domain(domain):
            return fail(f"'{domain}' is not on the allow list")
    elif not store.unblock_domain(domain):
        hint = ", but an imported list blocks it: use 'allow'" if store.is_blocked(domain) else ""
        return fail(f"'{domain}' was not blocked by hand{hint}")
    return 0
