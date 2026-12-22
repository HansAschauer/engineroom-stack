"""Write docker-compose.yml from domains.txt and docker-compose.yml.j2.

Run:  uv run --with jinja2 python generate_compose.py
"""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader


def read_domains(domains_file: str) -> list[dict]:
    """Read one site per line: ``domain [auth|authelia]``.

    ``auth`` protects the site with basic authentication (``auth@file``, see
    traefik/config/dynamic), ``authelia`` with single sign-on (``authelia@file``).
    For ``authelia`` the domain also needs an access_control rule in
    authelia/authelia/configuration.yml. Empty lines and lines starting with # are ignored.
    """
    path = Path(domains_file)
    if not path.exists():
        return []
    domains = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            name, *flags = line.split()
            domains.append({"name": name, "auth": "auth" in flags, "authelia": "authelia" in flags})
    return domains


def main() -> None:
    domains = read_domains("domains.txt")
    if not domains:
        raise SystemExit("No domains in domains.txt (copy domains.txt.example first).")
    env = Environment(loader=FileSystemLoader("."), trim_blocks=True, lstrip_blocks=True)
    rendered = env.get_template("docker-compose.yml.j2").render(domains=domains)
    out = Path("docker-compose.yml")
    out.write_text(rendered, encoding="utf-8")
    print(f"Written: {out.absolute()} ({len(domains)} sites)")


if __name__ == "__main__":
    main()
