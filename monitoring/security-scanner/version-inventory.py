#!/usr/bin/env python3
"""Prints what runs on this server, as JSON. Reads only, takes no arguments, prints no secrets.

Meant as the forced command of an SSH key, so that the scanner can ask for this list and nothing else:
  restrict,command="/usr/local/bin/version-inventory" ssh-ed25519 AAAA... security-scanner
"""
import glob
import json
import os
import platform
import re
import subprocess

# Image settings can contain anything, so only these names are ever printed.
VERSION_VARIABLES = {"REDIS_VERSION", "VALKEY_VERSION", "NGINX_VERSION", "MARIADB_VERSION", "MYSQL_VERSION",
                     "PHP_VERSION", "PG_VERSION", "NEXTCLOUD_VERSION", "MONGO_VERSION"}


def run(*command: str) -> str:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=60, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout if result.returncode == 0 else ""


def first_version(text: str) -> str:
    found = re.search(r"\d+(?:\.\d+)+", text)
    return found.group() if found else ""


def containers() -> list[dict]:
    result = []
    images = {}
    for identifier in run("docker", "ps", "-q").split():
        details = json.loads(run("docker", "inspect", identifier) or "[{}]")[0]
        if not details:
            continue  # stopped in the meantime
        image_id = details["Image"]
        if image_id not in images:
            images[image_id] = (json.loads(run("docker", "image", "inspect", image_id) or "[{}]") or [{}])[0]
        image = images[image_id]
        # The container keeps the image's variables even if the image itself was deleted.
        variables = dict(entry.partition("=")[::2] for entry in details["Config"].get("Env") or [])
        entry = {
            "name": details["Name"].lstrip("/"),
            "image": details["Config"]["Image"],
            "built": (image.get("Created") or "")[:10],
            "variables": {key: variables[key] for key in sorted(VERSION_VARIABLES & variables.keys())},
        }
        if "NEXTCLOUD_VERSION" in entry["variables"]:
            apps = run("docker", "exec", "-u", "www-data", identifier, "php", "occ", "app:list", "--enabled", "--output=json")
            entry["apps"] = (json.loads(apps) if apps.startswith("{") else {}).get("enabled", {})
        result.append(entry)
    return result


def host() -> dict:
    system = platform.freedesktop_os_release()
    marker = "/var/run/reboot-required"
    waiting = [line.split("/")[0] for line in run("apt", "list", "--upgradable").splitlines() if "/" in line]
    return {
        "name": platform.node(),
        "os": system.get("ID", ""),
        "os_version": system.get("VERSION_ID", ""),
        "kernel": platform.release(),
        "kernels_installed": sorted(os.path.basename(path)[8:] for path in glob.glob("/boot/vmlinuz-*")),
        "reboot_required_since": int(os.path.getmtime(marker)) if os.path.exists(marker) else 0,
        "packages_waiting": waiting,
        "software": {
            "docker": first_version(run("docker", "version", "--format", "{{.Server.Version}}")),
            "containerd": first_version(run("containerd", "--version")),
            "runc": first_version(run("runc", "--version")),
            "proxmox": first_version(run("pveversion")),
        },
    }


print(json.dumps({"format": 1, "host": host(), "containers": containers()}, indent=1))
