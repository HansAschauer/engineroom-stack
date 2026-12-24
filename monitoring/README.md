# monitoring

Two small scripts that look at your server from another machine and send push messages through
[ntfy](https://ntfy.sh). Both are optional and independent of each other.

| Directory | Question it answers | Runs |
|---|---|---|
| [`vps-watch/`](vps-watch/README.md) | Is the server still there, and are its certificates valid? | every 5 minutes |
| [`security-scanner/`](security-scanner/README.md) | Which published security holes concern the versions that run on it? | every 3 hours |

**Do not install them on the server they watch.** A server that is down cannot say so, and a list of its
weak spots does not belong on it. A small machine or container at home is enough: outgoing connections only,
no open port.

## What both need

- A Linux machine with systemd and Python (3.10 for `vps-watch`, 3.11 for `security-scanner`). No packages from PyPI.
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

`"language"` in either `config.json` is `en` or `de`. The configuration files contain a token: keep them out of git.
