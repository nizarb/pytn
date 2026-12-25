# Running a public server

The site takes its name from `SHORTPY_BASE_URL`, so yours shows your own domain.

Run one server process. Rate limits are kept in memory and data is in a single SQLite file, so
back up that file.

## Behind a reverse proxy

Set `FORWARDED_ALLOW_IPS` to the proxy's IP address as the server sees it. Without it, all
visitors share one rate limit. Don't use `*` if the server can be reached without the proxy,
because visitors could then fake their address.

## Abuse protection

| Variable | Default | Purpose |
|---|---|---|
| `SHORTPY_ABUSE_CONTACT` | none | Shown on the home page and on disabled links |
| `SHORTPY_RATE_REDIRECTS` | `300` | Redirects per minute for each address |
| `SHORTPY_RATE_PACKAGES` | `60` | Package lookups per minute for each address |
| `SHORTPY_RATE_API` | `300` | API requests per minute for each address, and the same for the dashboard |

Set a limit to `0` to turn it off.

```bash
shortpy-server blocklist add evil.example        # includes subdomains
shortpy-server blocklist import feed.txt --source feed-name
shortpy-server blocklist allow good.example      # overrides imported lists
shortpy-server blocklist list
shortpy-server link disable SLUG
```

The most specific entry wins, so allowing `good.example` doesn't unblock `bad.good.example` if a
list names it. Allowed domains stay allowed when a list is imported again.

Blocking a domain also stops existing links to it. An import accepts one domain per line, in plain
or hosts-file format, and replaces the previous import with the same `--source`. No blocklist is
included, so choose a feed whose license fits your use and import it on a schedule.

## Hosted accounts

Off by default. Accounts let other people sign in with GitHub and manage their own links.

1. Create a GitHub OAuth app with the callback URL `https://YOUR-DOMAIN/app/callback`.
2. Set `SHORTPY_GITHUB_CLIENT_ID` and `SHORTPY_GITHUB_CLIENT_SECRET`, and an `https://`
   `SHORTPY_BASE_URL`.

New accounts need an invite. Invite people by GitHub username, or set `SHORTPY_SIGNUPS=open` to let
anyone sign up. Existing accounts can always sign in.

The dashboard is at `/app`. Plan limits are in `packages/server/src/shortpy_server/plans.py`.

```bash
shortpy-server account invite GITHUB_USERNAME
shortpy-server account list
shortpy-server account suspend GITHUB_USERNAME
```

Suspending an account also stops its links. Links made with operator tokens belong to the operator,
not to an account.

## Billing

Off by default, and needs accounts. Payments go through [Paddle](https://www.paddle.com). Test in
Paddle's sandbox first.

| Variable | Value |
|---|---|
| `SHORTPY_PADDLE_CLIENT_TOKEN` | Client-side token. One starting with `test_` uses the sandbox. |
| `SHORTPY_PADDLE_PRICE_ID` | Price ID (`pri_...`) of the Pro subscription |
| `SHORTPY_PADDLE_WEBHOOK_SECRET` | Secret key of the notification destination |
| `SHORTPY_PADDLE_PORTAL_URL` | Your Paddle customer portal, where people sign in by email to cancel |

Create a notification destination for `https://YOUR-DOMAIN/app/webhooks/paddle` with all
`subscription.*` events. The server's clock must be accurate, because signatures older than
30 seconds are rejected.
