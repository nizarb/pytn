# Running a public server

The site takes its name from `PYTN_BASE_URL`, so yours shows your own domain.

Run one server process. Rate limits are kept in memory and data is in a single SQLite file, so
back up that file.

## Behind a reverse proxy

Set `FORWARDED_ALLOW_IPS` to the proxy's IP address as the server sees it. Without it, all
visitors share one rate limit. Don't use `*` if the server can be reached without the proxy,
because visitors could then fake their address.

## Abuse protection

| Variable | Default | Purpose |
|---|---|---|
| `PYTN_ABUSE_CONTACT` | none | Shown on the home page and on disabled links |
| `PYTN_RATE_REDIRECTS` | `300` | Redirects per minute for each address |
| `PYTN_RATE_PACKAGES` | `60` | Package lookups per minute for each address |
| `PYTN_RATE_API` | `300` | API requests per minute for each address, and the same for the dashboard |

Set a limit to `0` to turn it off.

```bash
pytn-server blocklist add evil.example        # includes subdomains
pytn-server blocklist import feed.txt --source feed-name
pytn-server blocklist allow good.example      # overrides imported lists
pytn-server blocklist list
pytn-server link disable SLUG
```

The most specific entry wins, so allowing `good.example` doesn't unblock `bad.good.example` if a
list names it. Allowed domains stay allowed when a list is imported again.

Blocking a domain also stops existing links to it. An import accepts one domain per line, in plain
or hosts-file format, and replaces the previous import with the same `--source`. No blocklist is
included, so choose a feed whose license fits your use and import it on a schedule.

## Privacy and terms

Write your own as Markdown files, then set `PYTN_PRIVACY_FILE` and `PYTN_TERMS_FILE` to their paths. They
appear at `/privacy` and `/terms`, with links in the footer and on the sign-in page. Restart the server
after changing them. In Docker, mount the files into the container.

## Hosted accounts

Off by default. Accounts let other people sign in with GitHub, by email, or either, and manage their own links. Both need an `https://`
`PYTN_BASE_URL`.

**GitHub:** create an OAuth app with the callback URL `https://YOUR-DOMAIN/app/callback`, then set
`PYTN_GITHUB_CLIENT_ID` and `PYTN_GITHUB_CLIENT_SECRET`.

**Email:** people get a link that signs them in once, so there are no passwords. Set
`PYTN_SMTP_HOST`, `PYTN_SMTP_USER`, `PYTN_SMTP_PASSWORD` and `PYTN_MAIL_FROM`. `PYTN_SMTP_PORT` is
587 by default, and 465 also works. The connection is always encrypted.

Signing in with GitHub and by email creates two separate accounts.

New accounts need an invite. Invite people by GitHub username or email address, or set `PYTN_SIGNUPS=open` to let
anyone sign up. Existing accounts can always sign in.

The dashboard is at `/app`. Plan limits are in `packages/server/src/pytn_server/plans.py`.

```bash
pytn-server account invite USERNAME_OR_EMAIL
pytn-server account list
pytn-server account suspend USERNAME_OR_EMAIL
```

Suspending an account also stops its links. Links made with operator tokens belong to the operator,
not to an account.

## Brand names

Accounts can't create short links named after well-known brands, such as `openai` or `git-hub`. People see
the list and how to ask for a name at `/brands`. Requests go to `PYTN_BRAND_CONTACT`, or to
`PYTN_ABUSE_CONTACT` if that isn't set.

Check that whoever asks represents the brand. Then invite them, have them sign in, and give them the name:

```bash
pytn-server brand grant openai USERNAME_OR_EMAIL
pytn-server brand reserve acme    # keep another name, or take back a grant
pytn-server brand release medium  # let anyone use a name
pytn-server brand list
```

These rules apply only to new links. Links that already exist keep working, so use `link disable` to stop one.
Operator tokens can use any name. The built-in names are in `packages/server/src/pytn_server/brands.txt`. Many come from
[Simple Icons](https://simpleicons.org), leaving out ordinary words.

## Billing

Off by default, and needs accounts. Payments go through [Paddle](https://www.paddle.com). Test in
Paddle's sandbox first.

| Variable | Value |
|---|---|
| `PYTN_PADDLE_CLIENT_TOKEN` | Client-side token. One starting with `test_` uses the sandbox. |
| `PYTN_PADDLE_PRICE_ID` | Price ID (`pri_...`) of the Pro subscription |
| `PYTN_PADDLE_WEBHOOK_SECRET` | Secret key of the notification destination |
| `PYTN_PADDLE_PORTAL_URL` | Your Paddle customer portal, where people sign in by email to cancel |

Create a notification destination for `https://YOUR-DOMAIN/app/webhooks/paddle` with all
`subscription.*` events. The server's clock must be accurate, because signatures older than
30 seconds are rejected.
