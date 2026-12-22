"""Extract and deploy SSL/TLS certificates from Traefik's acme.json file.

This tool parses Traefik's JSON certificate storage, compares certificates
against existing destination files on disk, and updates them idempotently.
Files are written atomically (temporary file in the same directory, then
rename), private keys are created with mode 0600 from the start, and the key
is put in place before the certificates. A shell hook can run when files changed.
"""

import argparse
from base64 import b64decode
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import tempfile

from cattrs import structure
from cattrs.errors import BaseValidationError
import platformdirs
import yaml

logger = logging.getLogger(__name__)

CONFIG_DIRS = [
    Path(__file__).parent,
    Path(platformdirs.user_config_dir("cert-extract", appauthor=False)),
]


@dataclass
class CertDeployment:
    """Target deployment specification for a single domain certificate set.

    Attributes:
        domain: Main domain name matching the entry in Traefik's acme.json.
        cert_path: Destination path for the leaf certificate file.
        fullchain_path: Destination path for the full chain certificate file.
        key_path: Destination path for the private key file.
        post_hook: Optional shell command executed only if files were updated.
    """

    domain: str
    cert_path: Path | None = None
    fullchain_path: Path | None = None
    key_path: Path | None = None
    post_hook: str | None = None


@dataclass
class Config:
    """Application configuration model.

    Attributes:
        acme_json_path: Path to Traefik's acme.json file.
        resolver: ACME resolver name configured in Traefik.
        deployments: List of certificate deployment target configurations.
    """

    acme_json_path: Path
    resolver: str
    deployments: list[CertDeployment]


def get_config(config_file: Path | str | None = None) -> Config:
    """Locate, load, and validate the YAML configuration file.

    Searches explicit file paths if provided, or checks default configuration
    directories for 'cert_extract.yaml'. Parses the YAML content into a strongly
    typed Config object using cattrs.

    Args:
        config_file: Path to a specific configuration file, or None for auto-discovery.

    Returns:
        Config: Validated application configuration.

    Raises:
        FileNotFoundError: If no configuration file can be located.
        SystemExit: If the configuration file fails cattrs structural validation.
    """
    if config_file is not None:
        config_files = [Path(config_file)]
    else:
        config_files = [config_dir / "cert_extract.yaml" for config_dir in CONFIG_DIRS]

    for c_file in config_files:
        if c_file.exists():
            logger.info(f"Loading configuration from {c_file}")
            with open(c_file, "r", encoding="utf-8") as f:
                config_data = yaml.safe_load(f)

            try:
                return structure(config_data, Config)
            except BaseValidationError as e:
                logger.error(f"Configuration validation error in {c_file}: {e}")
                raise SystemExit(1) from e

    raise FileNotFoundError("No configuration file found in the specified directories.")


PEM_CERT = re.compile(
    r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----\n?", re.DOTALL
)


def leaf_only(chain_pem: str) -> str:
    """Return only the first certificate (the leaf) of a PEM chain."""
    match = PEM_CERT.search(chain_pem)
    if match is None:
        raise ValueError("no PEM certificate found in chain")
    leaf = match.group(0)
    return leaf if leaf.endswith("\n") else leaf + "\n"


def needs_update(content: str, deploy_path: Path) -> bool:
    """True if deploy_path does not exist or holds different content."""
    if deploy_path.exists() and deploy_path.read_text(encoding="utf-8") == content:
        logger.info(f"{deploy_path} is up to date. No changes made.")
        return False
    action = "Updating" if deploy_path.exists() else "Creating"
    logger.info(f"{action} {deploy_path}.")
    return True


def write_temp(content: str, deploy_path: Path, mode: int) -> Path:
    """Write content to a new temporary file next to deploy_path and return its path.

    The file is created with `mode` from the start (mkstemp creates it as 0600,
    then it is widened if needed), so a private key is never readable by others,
    not even for a moment. Same directory, so the later rename is atomic.
    """
    deploy_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=deploy_path.parent, prefix=f".{deploy_path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
    except BaseException:
        os.unlink(tmp)
        raise
    return Path(tmp)


def deploy_certificates(config: Config) -> None:
    """Extract matching certificates from acme.json and deploy them to disk.

    Parses Traefik's acme.json, filters certificates matching target domains in the
    configuration, deploys updated files, and executes any post-deployment hooks if 
    changes occurred.

    Args:
        config: Validated application configuration object.
    """
    if not config.acme_json_path.exists():
        logger.error(f"ACME file not found at: {config.acme_json_path}")
        return

    with open(config.acme_json_path, "r", encoding="utf-8") as f:
        acme_data = json.load(f)

    resolver_data = acme_data.get(config.resolver, {})
    certificates = resolver_data.get("Certificates", [])

    if not certificates:
        logger.warning(
            f"No certificates found in acme.json for resolver '{config.resolver}'."
        )
        return

    target_domains = {d.domain for d in config.deployments}
    cert_list = [
        cert for cert in certificates if cert.get("domain", {}).get("main") in target_domains
    ]

    for cert in cert_list:
        domain = cert["domain"]["main"]
        deployment = next((d for d in config.deployments if d.domain == domain), None)
        if deployment is None:
            continue

        chain = b64decode(cert["certificate"]).decode("utf-8")
        key = b64decode(cert["key"]).decode("utf-8")

        # (content, target, mode), key first: the files are prepared completely,
        # then renamed into place one right after the other.
        wanted = []
        if deployment.key_path:
            wanted.append((key, Path(deployment.key_path), 0o600))
        if deployment.cert_path:
            wanted.append((leaf_only(chain), Path(deployment.cert_path), 0o644))
        if deployment.fullchain_path:
            wanted.append((chain, Path(deployment.fullchain_path), 0o644))

        changes = [(c, p, m) for c, p, m in wanted if needs_update(c, p)]
        if not changes:
            continue

        prepared = []
        try:
            for content, path, mode in changes:
                prepared.append((write_temp(content, path, mode), path))
        except BaseException:
            for tmp, _ in prepared:
                tmp.unlink(missing_ok=True)
            raise
        for tmp, path in prepared:
            os.replace(tmp, path)
            logger.info(f"Wrote {path}.")

        if deployment.post_hook:
            logger.info(f"Executing post_hook for {domain}: {deployment.post_hook}")
            subprocess.run(deployment.post_hook, shell=True, check=False)


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments for the CLI tool.

    Returns:
        argparse.Namespace: Parsed CLI options including configuration path and log settings.
    """
    parser = argparse.ArgumentParser(
        description="Extract certificates from Traefik's acme.json and deploy them."
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to the configuration file (YAML format).",
    )
    parser.add_argument(
        "-l",
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        type=str.upper,
        help="Set the logging output level (default: INFO).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Shorthand for --log-level DEBUG.",
    )
    return parser.parse_args()


def main() -> None:
    """Main application entry point."""
    args = parse_args()

    log_level = "DEBUG" if args.verbose else args.log_level
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    config = get_config(args.config)
    deploy_certificates(config)


if __name__ == "__main__":
    main()