# Changelog

One entry per release. A release is a git tag (`2026.12`, `2027.01`, ...).
Entries marked **Action required** need a step from you beyond pulling the new files;
everything else is picked up by `git pull` (or by applying `git diff <old>..<new>`) and `docker compose up -d`.

To see exactly what changed for one service between two releases:

```sh
git diff 2026.12..2027.01 -- authelia/
```

## 2026.12.11

- `ntfy/`: 2.39.0 -> 2.40.0, with [two security fixes](https://github.com/binwiederhier/ntfy/releases/tag/v2.40.0). The first start
  changes the database with users and tokens. Stop ntfy and copy `data/` before you update, so that you can go back.
- `monitoring/`: tested with ntfy 2.40.0, no changes.
- Same versions of everything else as 2026.12.10.

## 2026.12.10

- New and optional: `monitoring/backup-watch/`. Checks once a day, from another machine, whether the last backup is there, complete
  and fresh. For rsnapshot and for plain directories with dumps, and with a described format for everything else.
- New and optional: a heartbeat for `vps-watch`, `security-scanner` and `backup-watch`. They call an address after each run, and a
  service such as healthchecks.io raises the alarm when the calls stop. Without `"heartbeat"` in the `config.json`, nothing changes.
- New and optional: `monitoring/heartbeat.sh` does the same for any cron job.
- If you use the two existing scripts and want the heartbeat: copy `vps_watch.py` and `scanner.py` over the old ones, and add
  `"heartbeat"` to the configuration. Section "Heartbeat" in `monitoring/README.md`.
- Same versions of everything else as 2026.12.9.

## 2026.12.9

- New and optional: `ntfy/` (ntfy 2.39.0), push messages to your phone. With `notify.sh` for scripts and `cron-alert.sh`
  for cron jobs that report their failures.
- New and optional: `monitoring/`, two scripts for a second machine. `vps-watch` reports when the server cannot be
  reached or a certificate runs out. `security-scanner` compares the versions that run with published security
  advisories. Messages in English or German. Both use the ntfy server above.
- Nothing changes for the existing stacks. Same versions as 2026.12.8.

## 2026.12.8

- Tested with Docker 29.10.2 and Docker Compose 5.8.1. Nothing in the files had to change.
- `setup/generate-secrets.sh`: on Alpine Linux the last step failed and still said that all placeholders were replaced.
  Now it lists them there too. If you set up on Alpine, run it once more: existing files stay as they are.
- Same versions of everything else as 2026.12.7.

## 2026.12.7

- New, optional: `forgejo/`, Git hosting (Forgejo 15.0.15) with a web interface, over HTTPS and SSH. Nothing to do
  unless you want to use it: see `forgejo/README.md`.
- `traefik/`: two commented places for Git over SSH on port 222. Only comments, no restart needed.
- `setup/generate-secrets.sh` also creates `forgejo/secrets/secret_key`. Existing files stay as they are.
- Same versions of everything else as 2026.12.6.

## 2026.12.6

- Authelia keeps its sessions in Valkey (new container `authelia-valkey`, 9.2.2-alpine) and no longer in memory.
  Restarting or updating Authelia does not log everyone out any more. Valkey is the free fork of Redis. It sits in a
  network of its own that only Authelia can reach.
- **Action required**, before `docker compose up -d`: run `./setup/generate-secrets.sh` again in the root of the repository.
  It creates the new file `authelia/authelia/secrets/session_redis_password` and leaves the existing ones alone. Without
  that file, Docker creates an empty directory in its place, and Valkey does not start.
- This one change still logs everyone out, once.
- While Valkey is down, protected sites stay closed and nobody can log in. Authelia does not start without it.
- Same versions of everything else as 2026.12.5.

## 2026.12.5

- **Action required**: certificates now come over HTTP-01 instead of DNS-01. A server that is reachable from the
  internet does not need a DNS token. `myresolver` keeps its name, existing certificates stay, and only new
  certificates and renewals use the new way. Before you merge, choose one:
  - *Switch:* every hostname with a router has to point at this host in public DNS (A, and AAAA if there is one),
    and port 80 has to be reachable. Merge, `docker compose up -d`. After the first renewals, remove `DESEC_TOKEN`
    from `traefik/.env` and delete the token at your DNS provider.
  - *Stay with DNS-01:* keep your `dnsChallenge` lines under `myresolver` in `traefik/config/traefik.yaml`, and the
    `DESEC_*` lines in `traefik/docker-compose.yaml`. You have to, for hosts that are not reachable from the internet
    and for wildcard certificates.
- **Action required** if you use `tls.certresolver=httpresolver`: that resolver is gone, because `myresolver` now does the
  same. Change those labels to `myresolver` (Traefik requests a new certificate), or keep the block.
- Traefik has a fixed address in `traefik_net`: `172.19.198.200`. If a service has to trust the proxy (a mail server that
  reads the PROXY protocol, for example), let it trust this address and not the whole subnet: otherwise every container in
  the network can claim to be any visitor. If you changed the subnet, change the address to match.
- `docker compose up -d` recreates Traefik: everything behind it is unreachable for a few seconds.
- Same versions of everything as 2026.12.4.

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
