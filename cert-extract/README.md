# cert-extract

Copies certificates out of Traefik's `acme.json` into plain PEM files, for services that terminate
TLS themselves and need the files on disk, such as a mail server behind a TCP passthrough router.

Traefik keeps requesting and renewing the certificate. This script only copies it, once a night,
and only writes when something changed.

Background: blog post [Certificates for services that cannot ask Traefik](https://engineroom.ch23.de/posts/06-certificates-for-services-that-cannot-ask/).

## How it writes

- Every file goes to a temporary file in the target directory first, created with mode `600`.
  Certificates are widened to `644`, keys stay `600`. A key is never readable by others, not even briefly.
- When all files of one certificate are prepared, they are renamed into place, key first. A rename in
  one directory is atomic: readers see the old file or the new one.
- `post_hook` runs only if at least one file changed.

A service that watches the files sees a rename as "deleted" and "created", not as "modified".
Check how yours reacts (Mailu, for example, reconfigures and reloads).

## Setup

Needs [uv](https://docs.astral.sh/uv/). Run as root, because `acme.json` is readable by root only.

```sh
cd cert-extract
cp cert_extract.yaml.example cert_extract.yaml     # then edit it; not tracked by git
uv run cert-extract --config "$PWD/cert_extract.yaml" -v
```

Nightly, with absolute paths everywhere (cron has almost no `PATH`):

```cron
# /etc/cron.d/cert_extract
0 3 * * * root /usr/local/bin/uv run --directory /path/to/stack/cert-extract cert-extract --config /path/to/stack/cert-extract/cert_extract.yaml
```

## Configuration

| Field | Meaning |
|---|---|
| `acme_json_path` | Absolute path to Traefik's `acme.json` |
| `resolver` | Name of the certificate resolver in Traefik's static config (`myresolver` in this stack) |
| `deployments[].domain` | The certificate's **main** domain in `acme.json`. A name that is only a SAN does not match |
| `deployments[].key_path` | Private key, PEM |
| `deployments[].fullchain_path` | Certificate and intermediates, PEM. What most servers want |
| `deployments[].cert_path` | Leaf certificate only, PEM |
| `deployments[].post_hook` | Optional shell command, run only when a file changed |

Without `--config`, the script looks for `cert_extract.yaml` next to itself, then in
`~/.config/cert-extract/`.
