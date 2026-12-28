# engineroom-stack

The configuration behind the blog [Engine Room](https://engineroom.ch23.de): one VPS, one Traefik
reverse proxy, Authelia for single sign-on. Same file layout as the real server, with every own
name, domain and secret replaced by a placeholder.

The blog posts explain *why* things are set up this way. This repository is *what* to put where, and
how to follow later releases without starting over.

## Layout

```
traefik/                    reverse proxy, shared network traefik_net, certificates
  docker-compose.yaml
  config/traefik.yaml       static config (entry points, certificate resolvers)
  config/dynamic/           watched files: authelia@file and auth@file middlewares
authelia/                   login portal and OpenID Connect provider, with Valkey for the sessions
  docker-compose.yaml
  authelia/configuration.yml
  authelia/oidc.yml
  authelia/secrets/         your secret files (created by setup/generate-secrets.sh, not in git)
whoami/                     test service behind single sign-on, and the template for your own services
cert-extract/               copies certificates out of acme.json for services that need files (optional)
static-websites/            one nginx per static site, generated from a list of domains (optional)
forgejo/                    Git hosting, web and SSH (optional)
ntfy/                       push messages to your phone, and a wrapper for cron jobs (optional)
monitoring/                 alarms from a second machine: server down, certificates, security holes, backups (optional)
setup/generate-secrets.sh
versions.yaml               tested versions, and where to look for newer ones
CHANGELOG.md                what changed per release, and what you have to do
```

Each stack is one Compose project: `cd <dir> && docker compose up -d`.

## Before you start

- A Linux host with Docker and Docker Compose (versions in `versions.yaml`).
- A domain, with DNS records for `auth`, `traefik` and `whoami` under it, pointing at the host.
- Ports 80 and 443 reachable from the internet. Let's Encrypt checks each hostname over port 80 (HTTP-01).
  Not reachable, or in need of wildcard certificates? Use DNS-01: see the comments in
  `traefik/config/traefik.yaml` and `traefik/docker-compose.yaml`.

## Setup

```sh
git clone https://github.com/HansAschauer/engineroom-stack.git stack && cd stack
for d in traefik authelia whoami; do cp $d/.env.example $d/.env; done
./setup/generate-secrets.sh
```

Then replace the placeholders (next section), and start the stacks in this order:

```sh
(cd traefik && docker compose up -d)     # creates traefik_net
(cd authelia && docker compose up -d)
(cd whoami && docker compose up -d)
```

Open `https://whoami.<your domain>`: you should land on the login page, and after logging in see
the request, including the `Remote-User` header Authelia added.

## Placeholders: what to change

Every value you have to change is one of these strings. Search for them (Ctrl-F, or
`grep -rnE 'CHANGEME|example\.com' .`) until none is left outside `*.example` files and this README.

| Placeholder | Where | Replace with |
|---|---|---|
| `example.com` | `DOMAIN=` in the `.env` files, and the `email:` line in `traefik/config/traefik.yaml` | Your domain, your admin mail address |
| `CHANGEME_HTPASSWD_LINE` | `traefik/.env` | Output of `htpasswd -nB admin`, every `$` written as `$$`. Use a long random password |
| `CHANGEME_EMERGENCY_HOSTNAME` | `traefik/.env` | A hostname for the emergency dashboard. Not a secret: its certificate is in public logs |
| `CHANGEME_SMTP_PASSWORD` | `authelia/authelia/secrets/smtp_password` | Password of the mail account Authelia sends from |
| `CHANGEME_ARGON2_HASH` | `authelia/authelia/users_database.yml` | `authelia crypto hash generate argon2` (command in the file) |
| `CHANGEME_NTFY_TOKEN` | `ntfy/.env`, only if you use ntfy | Token of the user for scripts, see `ntfy/README.md` |
| `CHANGEME_CLIENT_SECRET_DIGEST` | `authelia/authelia/oidc.yml` | Digest of the OIDC client secret (command in the file) |

Names that are *ours*, not Traefik's or Authelia's vocabulary, and that you may keep or rename
consistently: entry points `web`/`websecure`, certificate resolvers `myresolver`/`dnsresolver`,
middlewares `authelia`/`auth`/`to-https`, routers and services `whoami`, `authelia`, `traefik`,
the network `traefik_net`, the OIDC policy `admins_only`.

## Following new releases

Releases are git tags (`2026.12`, `2027.01`, ...). The domain and all secrets live in untracked files;
Authelia's configuration reads the domain with `{{ mustEnv "DOMAIN" }}`. So the tracked files stay as
released, apart from the few places that are yours by nature.

1. Read `CHANGELOG.md` from your release up to the newest. Do the **Action required** steps in order.
2. Look at what changed for a service: `git diff 2026.12..2027.01 -- authelia/`
3. Back up first: at least `authelia/authelia/` (database and secrets) and `traefik/letsencrypt/`.
4. Merge. Keep your own edits (access rules, OIDC clients, the email line) committed on a branch of
   your own, then `git fetch --tags && git merge 2027.01`. Everything else of yours is in untracked files
   (`.env`, `secrets/`, `users_database.yml`), so conflicts only happen where we changed a line you changed too.
   Then `docker compose pull && docker compose up -d` per stack.

Several releases behind? Go through them one at a time, the same way.

## Optional: certificates as files

Services that terminate TLS themselves (a mail server behind a TCP passthrough router, for example)
need their certificate as files on disk. `cert-extract/` copies them out of Traefik's `acme.json` every
night. Setup and configuration: [cert-extract/README.md](cert-extract/README.md).

## Optional: static websites

`static-websites/` serves static sites (such as a blog built with Hugo) from directories on the host,
one small nginx container per site, optionally behind basic authentication or single sign-on.
See [static-websites/README.md](static-websites/README.md).

## Optional: Git hosting

`forgejo/` runs [Forgejo](https://forgejo.org): repositories with a web interface, over HTTPS and SSH.
See [forgejo/README.md](forgejo/README.md).

## Optional: push messages

`ntfy/` runs [ntfy](https://ntfy.sh), which sends push messages to your phone. With `notify.sh` for your scripts, and
`cron-alert.sh`, which reports cron jobs that fail. See [ntfy/README.md](ntfy/README.md).

## Optional: monitoring from a second machine

`monitoring/` has three scripts that send push messages through ntfy: `vps-watch` reports when the server cannot be
reached or a certificate runs out, `security-scanner` reports published security holes in the versions you run, and
`backup-watch` reports a backup that is missing, old or suspiciously small. They belong on **another machine**, not on the
server. A heartbeat raises the alarm when a script or any other job no longer runs. See [monitoring/README.md](monitoring/README.md).

## Not included (yet)

Mail, VPN and the other services the blog mentions. They will come stack by stack,
each with its own changelog entry.

## Warranty

None. This is a private setup, published so others can read it in context. Check everything
against your own needs before you run it.

## License

[MIT](LICENSE).
