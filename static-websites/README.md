# static-websites

Static websites behind Traefik: one small nginx container per site, serving a directory read-only.
No nginx configuration to write; Traefik's labels come from a template.

```sh
cp domains.txt.example domains.txt           # your sites; not tracked by git
uv run --with jinja2 python generate_compose.py
mkdir -p /opt/containers/static-website/www.example.com/site
docker compose up -d
```

Each line of `domains.txt` is `domain [auth|authelia]`. A site with `authelia` also needs an access rule
in `authelia/authelia/configuration.yml`. Put the files into `/opt/containers/static-website/<domain>/site`,
readable by everyone (directories `755`, files `644`), for example with
`rsync -rlt --delete --chmod=D755,F644 public/ /opt/containers/static-website/www.example.com/site/`.

Reference page: see the blog's stack section.
