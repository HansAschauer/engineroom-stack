# monitoring

Three small scripts that look at your server and its backups from another machine, and send push messages through
[ntfy](https://ntfy.sh). And a heartbeat, for the case that they can no longer do that. All are optional and independent of each other.

| Directory | Question it answers | Runs |
|---|---|---|
| [`vps-watch/`](vps-watch/README.md) | Is the server still there, and are its certificates valid? | every 5 minutes |
| [`security-scanner/`](security-scanner/README.md) | Which published security holes concern the versions that run on it? | every 3 hours |
| [`backup-watch/`](backup-watch/README.md) | Is the last backup there, complete and fresh? | once a day |
| [`heartbeat.sh`](#heartbeat-the-alarm-for-silence) | Did this job run at all? | around any cron job |

**Do not install the watchers on the server they watch.** A server that is down cannot say so, and a list of its
weak spots does not belong on it. A small machine or container at home is enough: outgoing connections only,
no open port.

## What the watchers need

- A Linux machine with systemd and Python (3.10, for `security-scanner` 3.11). No packages from PyPI.
- **Your own ntfy server**, with a topic for alarms: see [ntfy/](../ntfy/README.md).
- **One write-only ntfy account per script**, so that a stolen token can only send messages:

  ```sh
  docker exec -it ntfy ntfy user add vps-watch          # asks for a password, any long random one
  docker exec ntfy ntfy access vps-watch alarms write-only
  docker exec ntfy ntfy token add vps-watch         # prints the token for config.json
  ```

- **A second way to your phone** that does not depend on your server: a topic on the public ntfy.sh.
  Anybody who knows its name can read it, so make it random, and treat it like a password:

  ```sh
  openssl rand -hex 16
  ```

  The scripts only send fixed sentences there, without names or details. Subscribe to both topics in the ntfy app.

`"language"` in each `config.json` is `en` or `de`. The configuration files contain a token: keep them out of git.

## Heartbeat: the alarm for silence

A watcher that has died sends no message, and silence looks like good news. So let something outside wait for a sign of life,
and raise the alarm when it does *not* come. [healthchecks.io](https://healthchecks.io) does that. It is open source, and you can
[run it yourself](https://github.com/healthchecks/healthchecks), but then not on a machine that is being watched.

1. Create one check per job, with a boring name. Suggested times:

   | Job | Period | Grace time |
   |---|---|---|
   | `vps-watch` | 5 minutes | 1 hour |
   | `security-scanner` | 3 hours | 3 hours |
   | `backup-watch` | 1 day | 3 hours |

2. Let the alarm reach you in a way that touches none of your own machines. Mail to your own mail server does not count.
3. Put the address into `"heartbeat"` in the `config.json` of the script. Empty means off. The address is a secret: whoever has it
   can say "all is well".
4. The journal must say `heartbeat sent`. A wrong address also gets the answer "OK", followed by "(not found)". The scripts tell you.

The scripts leave the call out if a message was due and could not be delivered. A backup that is broken, but reported, still counts as
a sign of life: you know about it already.

**For any other job**, on any machine, there is `heartbeat.sh`. It runs a command and makes the call only if it succeeded:

```cron
# /etc/cron.d/backup
30 1 * * * root /path/to/stack/monitoring/heartbeat.sh /etc/heartbeat/backup /usr/local/bin/backup.sh
```

```sh
install -d -m 700 /etc/heartbeat && install -m 600 /dev/null /etc/heartbeat/backup      # then put the address into it
```

Together with [`cron-alert.sh`](../ntfy/README.md#cron-jobs-that-report-their-failures), a failure is reported at once with the last
lines of the output, and silence after the grace time:

```cron
30 1 * * * root /path/to/stack/ntfy/cron-alert.sh backup /path/to/stack/monitoring/heartbeat.sh /etc/heartbeat/backup /usr/local/bin/backup.sh
```

**Try it once.** Stop a job on purpose and wait for the alarm. Let the pause end by itself, so that you cannot forget it:

```sh
systemctl stop vps-watch.timer
systemd-run --on-active=80min systemctl start vps-watch.timer
```

Tests for `heartbeat.sh`: `python3 -m unittest` in this directory.
