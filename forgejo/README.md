# forgejo

Git hosting with a web interface at `https://git.<your domain>`, and Git over SSH on port 222.
SQLite as the database, so it is one container. Needs the traefik stack.

1. A DNS record for `git.<your domain>`, pointing at the host.
2. Open port 222 in Traefik: remove the `#` in front of `"222:222"` in `traefik/docker-compose.yaml` and of the
   two `ssh-forgejo` lines in `traefik/config/traefik.yaml`. Then `cd traefik && docker compose up -d --force-recreate`.
   Everything behind Traefik is unreachable for a few seconds. Only HTTPS is fine for you? Skip this step.
   Traefik then logs an error about the missing entry point, and Git over HTTPS works all the same.
3. From the root of the repository: `cp forgejo/.env.example forgejo/.env` (your domain), then `./setup/generate-secrets.sh`.
4. Start it, and create the first user. There is no installation page:

   ```sh
   cd forgejo && docker compose up -d
   docker exec -u git forgejo forgejo admin user create --admin \
     --username yourname --email you@example.com --random-password
   ```

   The command prints the password. Forgejo asks for a new one at the first login. The name `admin` is reserved.

Back up `data/` **and** `secrets/`, with the container stopped.

Reference page: see the blog's stack section.
