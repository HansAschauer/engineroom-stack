# Changelog

One entry per release. A release is a git tag (`2026.12`, `2027.01`, ...).
Entries marked **Action required** need a step from you beyond pulling the new files;
everything else is picked up by `git pull` (or by applying `git diff <old>..<new>`) and `docker compose up -d`.

To see exactly what changed for one service between two releases:

```sh
git diff 2026.12..2027.01 -- authelia/
```

## 2026.12.4

- New, optional: `static-websites/`, one nginx container (1.31.11-alpine) per static site, generated from
  `domains.txt`, optionally behind `auth@file` or `authelia@file`. Nothing to do unless you want to use it:
  see `static-websites/README.md`.
- Same versions of everything else as 2026.12.3.

## 2026.12.3

- New, optional: `cert-extract/`, which copies certificates out of Traefik's `acme.json` as PEM files for services
  that terminate TLS themselves. Version 0.2.0: keys are created with mode 600 from the start, all files are replaced
  atomically (key first), and `cert_path` gets the leaf certificate only. Nothing to do unless you want to use it:
  see `cert-extract/README.md`.
- Same versions of Traefik, Authelia and whoami as 2026.12.

## 2026.12.2

- **Action required** if your password for the emergency dashboard is short or guessable: replace it with a long
  random one. Earlier comments suggested that its hostname stays unknown. It does not: it gets a certificate,
  and every certificate is listed in public logs. Only the password protects that route.
- The placeholder `CHANGEME_SECRET_HOSTNAME` is now called `CHANGEME_EMERGENCY_HOSTNAME`. An existing `.env` needs no
  change. Only comments and placeholders changed, same versions as 2026.12.

## 2026.12.1

- Authelia: the comment on starting without a mail server was incomplete. Replacing the `smtp` block is not
  enough, the `AUTHELIA_NOTIFIER_SMTP_PASSWORD_FILE` line in `authelia/docker-compose.yaml` has to go too.
  Otherwise Authelia sees two notifiers and does not start. Only comments changed, same versions as 2026.12.

## 2026.12 (first release)

- Traefik 3.7.23, Authelia 4.39.28, whoami 1.12.0.
- Stacks: `traefik/` (proxy, shared network, certificates), `authelia/` (login portal and OpenID Connect
  provider), `whoami/` (test service behind single sign-on).
- Secrets are files in `authelia/authelia/secrets/`, created by `setup/generate-secrets.sh`.

Known and deliberate:

- `traefik/config/traefik.yaml` sets `core.defaultRuleSyntax: v2` for the redirect router's
  `HostRegexp(`{host:.+}`)`. The option is deprecated since Traefik 3.4 and will go with the next major
  version. A release before that will move the redirect and mark the change **Action required**.
