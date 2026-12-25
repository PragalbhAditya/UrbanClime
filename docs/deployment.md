# Putting UrbanClime on a server

`docker-compose.production.yml` turns the local setup into one for a server: HTTPS with certificates that renew
themselves, real email, backups every night that are tested by restoring them, and an email when something breaks.

It has been tested with `infrastructure/check_production.py`, on one computer and with a local certificate. **It has never
run on a public server**, with a real domain, a certificate from Let's Encrypt or a real mail provider.

## What you need

- A Linux server with an Intel or AMD processor (Radiance has no build for Arm), Docker with Compose 2.24 or newer, and about
  8 GB for the images. Memory: the workers may use up to 16 GB if all six are busy at once. With 8 GB, run one of each and leave out the ones
  you don't sell.
- A domain with two addresses that point to the server: `urbanclime.example.com` and `files.urbanclime.example.com`.
- Ports 80 and 443 open. Nothing else has to be, except your own way in, such as SSH.
- A mail provider that gives you an SMTP server.

## Start

```sh
git clone https://github.com/PragalbhAditya/UrbanClime.git && cd UrbanClime
cp .env.production.example .env && chmod 600 .env     # then fill it in
docker compose up -d --build --wait
```

Register in the browser, open the link in the email, then make yourself the platform's administrator:

```sh
docker compose exec api python -m app.cli grant-platform-admin you@example.com
```

"Run the platform" now appears under your name. To leave out a study, for example outdoor heat because of
[SOLWEIG's licence](architecture/overview.md#licensing-of-scientific-engines), add `--scale worker-outdoor=0`.

The app refuses to start in production without HTTPS addresses, or with a password from `.env.example`.

## What can be reached from outside

Only Caddy, on ports 80 and 443. It passes the app's address on to nginx. On the files address it lets
through nothing but downloads with a link the app has signed, which stop working after five minutes.

## Update

```sh
docker compose exec backup backup now      # first
git pull
docker compose up -d --build --wait        # also updates the database
```

People can't use the app for the few seconds in which it is replaced. A simulation that was running fails and can be run again.
Dependabot proposes updates of everything the project depends on once a week (`.github/dependabot.yml`).

## Backups

Every night at `BACKUP_AT` (UTC) the `backup` service copies the database and all stored files to `BACKUP_FOLDER`. Then it
restores that copy into a separate database and checks that every file it mentions is there with the right size. If anything fails,
`ERROR_EMAILS_TO` gets an email, nothing old is cleared away, and `docker compose ps` shows the service as unhealthy after 26 hours.

| Task | Command |
|---|---|
| Copy now | `docker compose exec backup backup now` |
| Show the copies | `docker compose exec backup backup list` |
| Prove that a copy can be restored | `docker compose exec backup backup check 2026-12-25T203000Z` |

**Keep a second copy somewhere else.** If the server is lost, so is a folder on it. Set `BACKUP_REMOTE=away:my-bucket` in `.env` and say
in `.env.backup` how to reach it, with [rclone's](https://rclone.org/docs/#environment-variables) settings:

```sh
RCLONE_CONFIG_AWAY_TYPE=s3
RCLONE_CONFIG_AWAY_PROVIDER=AWS
RCLONE_CONFIG_AWAY_REGION=ap-south-1
RCLONE_CONFIG_AWAY_ACCESS_KEY_ID=...
RCLONE_CONFIG_AWAY_SECRET_ACCESS_KEY=...
```

Someone who takes over the server could delete that copy too, so switch on versions or a lock for the bucket. The copies hold everything
customers entered and aren't encrypted: protect both places, or put rclone's `crypt` in front of the second one.

Files that customers delete stay in the copies for `BACKUP_KEEP_DAYS`, then they are gone.

### Restore

On the same server, or on a new one after "Start" with the old `.env` and the backup folder in place:

```sh
docker compose stop api $(docker compose config --services | grep worker)
docker compose run --rm --no-deps backup restore 2026-12-25T203000Z
docker compose up -d --wait
```

The database that was there is kept as `urbanclime_before_…`, so a wrong restore can be undone. Remove it when you are sure:
`docker compose exec db dropdb -U urbanclime urbanclime_before_…`. Everything entered after the copy was made is lost, so at worst a day.

Everybody has to sign in again. **Changes to who may do what are undone too**, so make these again: passwords changed, people removed or given
another role, invitations withdrawn and station keys replaced since the copy. Files that customers had deleted by then don't come back.
Files uploaded since then stay in the storage, because the database that was kept still lists them, but nobody sees them in the app.

## Knowing when something is wrong

- **Errors:** whatever the app or a worker logs as an error is mailed to `ERROR_EMAILS_TO`, once an hour for each kind. The mail says where
  in the code it happened, with numbers and ids only. Any other words can hold what a customer typed, so they are only in the log.
- **Logs:** `docker compose logs --since 1h api`. Each answer carries an `X-Request-ID`, which the log repeats. Logs are cut at 50 MB for each service.
- **Is it up?** Nothing on the server can tell you that the server is down. Let an outside service open
  `https://urbanclime.example.com/api/v1/health/ready` every few minutes. It answers 503 when the database, the queue or the storage fails.
- Errors in a visitor's browser aren't reported.

## Plans and payments

Until you add a plan, nothing is limited. Under "Run the platform" you set the plans, their prices, and how many people, projects,
simulations a month and megabytes each includes. A plan can be for everyone who has none of their own.

An owner or admin of an organization asks for a plan on their Subscription page, and you get an email. You agree the payment, change their plan, and
write down the invoice and the payment. **UrbanClime moves no money, and what it lists isn't a tax invoice.** For online payment you need an
account with a payment provider. `apply` in `app/billing.py` is the one function its notification would have to call.

- When a subscription ends, the plan for everyone applies. If there is none, the old limits stay.
- A smaller plan deletes nothing. It only stops new things until there is room again.
- Reports, and simulations that failed or were cancelled, don't count.
- Everyone who registers gets an organization of their own, and so the plan for everyone. Someone could register again to get it twice.
- You see how much customers use, and never their projects.

## Before real customers

- Replace the free [map services](architecture/overview.md#open-data) with your own or paid ones, and read Planetary Computer's terms.
- Have a lawyer look at SOLWEIG's GPL-3.0, at a privacy policy and at terms of use. None of the three exists yet.
- Restore a copy on a second server once, so you know how long it takes.
