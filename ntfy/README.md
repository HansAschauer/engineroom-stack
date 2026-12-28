# ntfy

Push messages to your phone from scripts and services, at `https://ntfy.<your domain>`. A message is one HTTP request.
One container, needs the traefik stack.

Background: [An alarm that still works when the server does not](https://engineroom.ch23.de/posts/who-watches-the-server/).

## Setup

1. A DNS record for `ntfy.<your domain>`, pointing at the host.
2. From the root of the repository:

   ```sh
   cp ntfy/.env.example ntfy/.env && chmod 600 ntfy/.env      # then put your domain into it
   mkdir -m 700 ntfy/data                                     # ntfy's database would be readable by every user on the host
   cd ntfy && docker compose up -d
   ```

3. A user for yourself, who may do everything. The command asks for a password:

   ```sh
   docker exec -it ntfy ntfy user add --role=admin yourname
   ```

4. A user for scripts, who may only write to one topic. The password is never needed again, so make it long and random.
   The last command prints a token: put it into `ntfy/.env` as `NTFY_TOKEN`.

   ```sh
   docker exec -it ntfy ntfy user add scripts
   docker exec ntfy ntfy access scripts alarms write-only
   docker exec ntfy ntfy token add --label "notify.sh" scripts
   ```

5. On the phone, install the ntfy app. In its settings, enter your server as the default server and add yourself under
   "Manage users". Subscribe to `alarms`. On Android, switch on instant delivery. iPhones need one more line, see the end of `server.yml`.
6. Try it, with the app closed and the screen off:

   ```sh
   ./notify.sh "Hello" "The first message"
   ```

Give every machine and every service its own user, with `write-only` on the topic it needs. Then you can withdraw one
token (`ntfy token remove`) without touching the others.

## Cron jobs that report their failures

`cron-alert.sh` runs a command and stays silent unless it fails:

```cron
# /etc/cron.d/backup
30 1 * * * root /path/to/stack/ntfy/cron-alert.sh backup /usr/local/bin/backup.sh
```

It needs a command that really ends with an error when something goes wrong. In a shell script, begin with `set -e`, and
in bash also `set -o pipefail`.

It cannot report a job that never started. For that, see [Heartbeat](../monitoring/README.md#heartbeat-the-alarm-for-silence).

## What it cannot report

That the server is down: then ntfy is down too. That takes a second machine, see [monitoring/](../monitoring/README.md).

Back up `data/auth.db` with the container stopped. It has the users and tokens. The rest of `data/` are messages of the last 48 hours.
