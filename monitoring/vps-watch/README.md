# vps-watch

Watches a server from outside. Runs every 5 minutes on another machine and does three things:

1. **Can your ntfy server be reached?** After three failures in a row: a message through the public ntfy.sh, repeated daily,
   and an all-clear afterwards. If ntfy.sh does not answer either, the problem is most likely the watcher's own internet
   connection, and nothing is counted.
2. **Once a day: are the certificates valid** for 14 more days, as a client sees them? This message goes through your own ntfy.
3. **Once a week: a quiet sign of life** on both channels. If it stops coming, the watcher is broken.

Background: [An alarm that still works when the server does not](https://engineroom.ch23.de/posts/who-watches-the-server/).

## Setup

First see "What the watchers need" in [../README.md](../README.md). Then, as root on the watching machine, in this directory:

```sh
install -d /usr/local/lib/vps-watch && install -m 644 vps_watch.py /usr/local/lib/vps-watch/
install -d -m 700 /etc/vps-watch && install -m 600 config.json.example /etc/vps-watch/config.json
install -m 644 vps-watch.service vps-watch.timer /etc/systemd/system/
```

Edit `/etc/vps-watch/config.json`:

| Setting | Meaning |
|---|---|
| `own` | Your ntfy server, the topic, and the token of the write-only account |
| `public` | ntfy.sh and your random topic |
| `failures_needed` | Failures in a row before the alarm. 3 means 10 to 15 minutes |
| `targets` | `host:port` for TLS from the start (443, 465, 993), `smtp://host:port` for STARTTLS (25, 587) |
| `warn_days` | Warn when a certificate is valid for fewer days than this |
| `heartbeat` | Optional. Address to call after each run, see [Heartbeat](../README.md#heartbeat-the-alarm-for-silence) |

Try it without sending anything, then switch it on:

```sh
python3 /usr/local/lib/vps-watch/vps_watch.py /etc/vps-watch/config.json /tmp --dry-run
systemctl daemon-reload && systemctl enable --now vps-watch.timer
systemctl start vps-watch.service && journalctl -u vps-watch -n 20
```

The first real run sends the sign of life on both channels, so you see at once whether token, topics and phone work.
The service runs as a throwaway user. systemd hands it a private copy of the configuration, which stays readable by root only.

## Tests

`python3 -m unittest` starts two fake ntfy servers on localhost. Nothing leaves the machine.
