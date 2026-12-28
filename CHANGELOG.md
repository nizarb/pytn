# Changelog

`pytn-cli` and `pytn-server` are released together, with the same version number.

## 0.1.1 (2026-12-28)

- About 3,000 well-known brand names are kept for their owners, who can ask for them at `/brands`
- `pytn-server brand` gives a name to its owner, or reserves or releases one
- `/brands` is now a page, so it can no longer be a short link

## 0.1.0 (2026-12-28)

First release.

- Short links with custom or random slugs, click counts, an API and read or write tokens
- Links to any Python package's docs, source, changelog, issues or homepage
- `pytn` command line and Python client (`pytn-cli`)
- Links kept in a YAML file, synced from the command line or a GitHub Action
- Domain blocklist, allow list, link disabling and rate limits
- Optional accounts with GitHub or email sign-in and invites, and optional billing with Paddle
