# security-scanner

Compares the versions that run on your server with published security advisories, and sends a message when one of them
concerns you. Fixed rules, no language model. It only reads, and never updates anything.

Background: [Which of these security holes are mine?](https://engineroom.ch23.de/posts/which-holes-are-mine/)

- **At once:** your version is affected and the hole is known to be exploited, or it is rated high or critical and the
  service is `public`. Repeated every 3 days until it is fixed.
- **Once a day:** everything else that is new. The title says whether anything needs attention.
- **Once a week:** a sign of life, with the containers nobody checks.
- **A source that does not answer** is reported after a day. It never counts as "nothing found".

| File | Runs on | Purpose |
|---|---|---|
| `version-inventory.py` | the server | Prints the running versions as JSON. The only thing the scanner's SSH key can do |
| `scanner.py`, `versions.py`, `texts.py` | the other machine | Rules, version ranges, messages |
| `config.json.example` | the other machine | The services of this repository |

Sources: security advisories on GitHub, releases on GitHub and Codeberg, the
[list of exploited holes](https://www.cisa.gov/known-exploited-vulnerabilities-catalog) from CISA,
[endoflife.date](https://endoflife.date), and optionally the warnings of the German BSI.

## Setup

First see "What the watchers need" in [../README.md](../README.md). The commands are for Debian and Ubuntu, as root.

**1. On the other machine:** user, files and an SSH key.

```sh
apt install openssh-client python3
useradd --system --home-dir /var/lib/security-scanner --shell /usr/sbin/nologin scanner
install -d /usr/local/lib/security-scanner
install -m 644 scanner.py versions.py texts.py /usr/local/lib/security-scanner/
install -d -m 750 -g scanner /etc/security-scanner
install -m 640 -g scanner config.json.example /etc/security-scanner/config.json
install -m 644 security-scanner.service security-scanner.timer /etc/systemd/system/
ssh-keygen -t ed25519 -N '' -C security-scanner -f /etc/security-scanner/id_ed25519
chown scanner /etc/security-scanner/id_ed25519
```

**2. On the server:** the inventory script, and the key with exactly one permission.

```sh
install -m 755 version-inventory.py /usr/local/bin/version-inventory
version-inventory                                       # look at what it tells
```

Add one line to `/root/.ssh/authorized_keys`, with the content of `id_ed25519.pub` at the end:

```
restrict,command="/usr/local/bin/version-inventory" ssh-ed25519 AAAA... security-scanner
```

Whoever has this key gets the list of versions, whatever they ask for: no shell, no other command, no forwarding.
It has to be root (or a member of the group `docker`, which is as good as root), because the script asks Docker.

**3. On the other machine:** tell SSH which server to trust. Compare the fingerprint with the one the server shows for
`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`, before you go on.

```sh
ssh-keyscan -t ed25519 vps.example.com >> /etc/ssh/ssh_known_hosts
ssh-keygen -lf /etc/ssh/ssh_known_hosts
```

**4. Configure** `/etc/security-scanner/config.json` (next section), try it without sending anything, then switch it on:

```sh
runuser -u scanner -- python3 -B /usr/local/lib/security-scanner/scanner.py /etc/security-scanner/config.json /var/lib/security-scanner --dry-run
systemctl daemon-reload && systemctl enable --now security-scanner.timer
systemctl start security-scanner.service && journalctl -u security-scanner -n 50
```

## Configuration

| Setting | Meaning |
|---|---|
| `language` | `en` or `de` |
| `own` | Your ntfy server, topic and token. These messages name programs and holes, so do not use a public topic |
| `public` | Optional. Gets only "Please look at your own messages.", at most once a day |
| `servers` | Name, SSH address and key. `exposure` overrides the exposure of single services on this server: `{"Forgejo": "internal"}` |
| `services` | What to check, see below |
| `heartbeat` | Optional. Address to call after each run, see [Heartbeat](../README.md#heartbeat-the-alarm-for-silence) |
| `limits` | Time spans in days, and from how many waiting packages on to mention them |
| `not_checked_on_purpose` | Regular expression for images that the weekly message should not list as unchecked |
| `accepted` | Advisories that do not concern you: `{"id": "GHSA-...", "reason": "...", "until": "2027-06-30"}`. `until` is optional |
| `bsi_words` | Optional. Regular expression for program names in the warnings of the German BSI, such as `"^(nginx\|MariaDB\|PostgreSQL)(?![\\w-])"`. They are in German and do not say which versions are affected. Useful for programs without advisories on GitHub |

### A service

```json
{"name": "Valkey", "image": "valkey/valkey", "variable": "VALKEY_VERSION",
 "advisories": "valkey-io/valkey", "exposure": "internal", "eol": "valkey"}
```

| Field | Meaning |
|---|---|
| `image` | Regular expression for the image name. Or `software`: `docker`, `containerd`, `runc`, `proxmox` |
| `variable` | Take the version from this variable in the image, not from the tag. The names allowed are in `version-inventory.py` |
| `advisories` | GitHub repository whose advisories are read |
| `packages` | Regular expression for the package name inside an advisory, if a project publishes several products together |
| `releases` | For projects without advisories: report newer releases in your own line. `branch_depth` 1 stays within 15.x, 2 within 3.7.x. With `"alert": true`, a new release of a `public` service is urgent |
| `exposure` | `public`: anybody can reach it. `login`: behind single sign-on. `internal`: only other containers |
| `eol` | Product name at [endoflife.date](https://endoflife.date) |

More examples:

```json
{"name": "PHP", "image": "^nextcloud:", "variable": "PHP_VERSION", "advisories": "php/php-src", "exposure": "public", "eol": "php"},
{"name": "PostgreSQL", "image": "postgres", "variable": "PG_VERSION", "exposure": "internal", "eol": "postgresql"},
{"name": "Nextcloud", "image": "^nextcloud:", "variable": "NEXTCLOUD_VERSION", "advisories": "nextcloud/security-advisories",
 "packages": "^Server$", "exposure": "public", "eol": "nextcloud", "apps": {"calendar": "Calendar", "contacts": "Contacts"}}
```

`apps` is only for Nextcloud: the app's id, and its name in the advisories.

## Does the alarm go off?

With everything up to date, a working scanner and a broken one look the same. Let it read an old version once. This prints
the messages and sends nothing:

```sh
cd /tmp && ssh -i /etc/security-scanner/id_ed25519 root@vps.example.com | sed 's/traefik:v3[0-9.]*/traefik:v3.7.22/' > fake.json
python3 -B /usr/local/lib/security-scanner/scanner.py /etc/security-scanner/config.json /tmp --dry-run --inventory fake.json
rm fake.json
```

## Limits

- It compares lists. It does not test the server and does not notice a break-in.
- Version ranges in advisories are written by hand. If one cannot be read, it is reported as "please check".
- It does not know whether you use the affected feature.
- Distributions often fix a hole without changing the version number. If Docker comes from Debian or Ubuntu itself
  (`docker.io`) and not from Docker's own repository, expect findings that are long fixed. Remove `docker`,
  `containerd` and `runc` from `services` then.
- System packages are not compared one by one. Leave those to `unattended-upgrades`. Waiting packages are listed with `apt`,
  so on other distributions that part stays empty.
- GitHub answers 60 requests per hour and address without a login. One run needs one to three per project.

## Tests

`python3 -m unittest`. Most version ranges in there are copied from real advisories.
