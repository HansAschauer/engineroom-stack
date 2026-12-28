# backup-watch

Looks at the backup from another machine, once a day, and says whether it is there, complete and fresh. It does not wait for the
backup to complain. So it also notices a backup that never started, or that quietly kept old data.

Background: [The alarm that goes off when nothing happens](https://engineroom.ch23.de/posts/dead-mans-switch/) (from 5 January 2027).

- **Did the last run** start on time, finish, and finish without errors? (rsnapshot)
- **Is each important file there**, new enough, big enough, and not suddenly half the size?
- **Is there still room** on the disk?

If something is wrong, there is one message per day until it is repaired. A full disk is repeated once a week. If all is well,
there is one quiet message per week.

| File | Runs on | Purpose |
|---|---|---|
| `backup_status.py` | the machine with the backups | Prints their state as JSON. The only thing the watcher's SSH key can do |
| `backup_watch.py` | another machine | Compares the state with what you expect, and sends the messages |

## Setup

First see "What the watchers need" in [../README.md](../README.md). All commands as root.

**1. Where the backups are:**

```sh
install -m 755 backup_status.py /usr/local/sbin/backup-status
install -m 644 backup-status.json.example /etc/backup-status.json      # then edit it, see below
backup-status                                                          # look at what it tells
```

**2. On the watching machine:** files and an SSH key.

```sh
install -d /usr/local/lib/backup-watch && install -m 644 backup_watch.py /usr/local/lib/backup-watch/
install -d -m 700 /etc/backup-watch && install -m 600 config.json.example /etc/backup-watch/config.json
install -m 644 backup-watch.service backup-watch.timer /etc/systemd/system/
ssh-keygen -t ed25519 -N '' -C backup-watch -f /etc/backup-watch/id_ed25519
ssh-keyscan -t ed25519 backup.example.com > /etc/backup-watch/known_hosts
ssh-keygen -lf /etc/backup-watch/known_hosts      # compare with /etc/ssh/ssh_host_ed25519_key.pub on the other side
```

**3. Where the backups are:** one line in `/root/.ssh/authorized_keys`, with the content of `id_ed25519.pub` at the end. Whoever has
this key gets the state of the backups, whatever they ask for: no shell, no files, no forwarding. If another user can read the
backups and the log, use that one instead of root.

```
restrict,command="/usr/local/sbin/backup-status" ssh-ed25519 AAAA... backup-watch
```

**4. Edit** `/etc/backup-watch/config.json`, try it without sending anything, then switch it on:

```sh
python3 /usr/local/lib/backup-watch/backup_watch.py /etc/backup-watch/config.json /tmp --dry-run
systemctl daemon-reload && systemctl enable --now backup-watch.timer
systemctl start backup-watch.service && journalctl -u backup-watch -n 20
```

The timer runs at 09:00. Choose a time at which the backup has certainly finished.

## Configuration

`/etc/backup-status.json`, where the backups are:

| Setting | Meaning |
|---|---|
| `snapshots` | `snapshot_root` of rsnapshot, or any directory with backups |
| `intervals` | The names after `retain` in `rsnapshot.conf`, in the same order. The first one is the one that fetches data. **Leave this out if you do not use rsnapshot** |
| `log` | `logfile` in `rsnapshot.conf`. It is switched off by default, so remove the `#` there |
| `rsnapshot_config` | Only needed if several configurations write to the same log |
| `files` | What to look at: a name, and a path below the newest snapshot (or below `snapshots`). `*` is allowed, the newest match counts |

`/etc/backup-watch/config.json`, on the watching machine:

| Setting | Meaning |
|---|---|
| `status_command` | How to get the state. `{credentials}` is the directory with the key |
| `max_run_age_hours` | Per interval: how old the last run may be. Leave it out without rsnapshot |
| `files` | The same names again, with limits. `max_age_hours` counts back from the start of the last run (without rsnapshot: from now). Leave it out for files that rarely change. `min_bytes` catches empty dumps |
| `disk_warn_percent` | From when on the disk is worth a message |
| `own`, `public`, `heartbeat`, `language` | See [../README.md](../README.md) |

Good candidates for `files` are database dumps with the date of the night. A folder full of photos says little: it looks the same
with and without last night's backup.

## Not rsnapshot?

**Dumps or archives in a directory:** leave out `intervals`, `log`, `rsnapshot_config` and `max_run_age_hours`.

```json
{ "snapshots": "/srv/backup", "files": [ { "name": "Database dump", "path": "db/*.sql.gz" } ] }
```

**Another backup program** (restic, Borg, ...): write a small script that prints this, and let the SSH key start it instead of
`backup-status`. Times are seconds since 1970. `runs` may be `{}`, and `previous` may be `null`.

```json
{
  "now": 1798444800, "utc_offset": 3600,
  "runs": { "daily": { "started": 1798420800, "finished": 1798424400, "result": "ok", "errors": [] } },
  "files": [ { "name": "Database dump", "newest": { "modified": 1798415000, "size": 5000000 }, "previous": null } ],
  "disk_used_percent": 68.0, "inodes_used_percent": 11.0
}
```

`result` is `ok`, `warnings`, `errors` or `unfinished`. The lines in `errors` go into the message. Take the times from the backup
itself, not from the job that made it. That is the whole point.

## Does the alarm go off?

Ask for more than there is. This prints the message and sends nothing:

```sh
sed 's/"min_bytes": [0-9]*/"min_bytes": 999999999999/' /etc/backup-watch/config.json > /etc/backup-watch/test.json
python3 /usr/local/lib/backup-watch/backup_watch.py /etc/backup-watch/test.json /tmp --dry-run
rm /etc/backup-watch/test.json
```

## Limits

- Fresh, large files are a good sign and no proof. Only a restore is.
- It knows the items on its list. A new service that nobody added is missing from the backup and from the check.
- If somebody deletes half of the photos, the backup copies that faithfully, and nothing here notices.

## Tests

`python3 -m unittest`. Nothing leaves the machine. Also tried with rsnapshot 1.5.1 on Debian 13.
