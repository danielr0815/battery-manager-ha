"""Avoid carrying private local input into any of the public views."""

import ipaddress
import re


def public(data: str):
    """Stop accidentally copying local reports, secrets or absolute workstation paths."""
    forbidden = (
        r"(?i)(?:\.codex(?:-artifacts)?/|\.playwright-mcp|\.local_dev/|"
        r"file://|(?:dev_secrets|local_config|\.storage|\.hacs|\.ssh|\.aws)/|"
        r"(?:/root/|/home/|/Users/)[^/\s]+|/tmp/|-----BEGIN [A-Z ]*PRIVATE KEY|"
        r"bearer\s+[A-Za-z0-9._-]{12,}|https?://[^/\s]+@|"
        r"[?&](?:access_token|token|key)=[^ &]+)"
    )
    message = "Privater Inhalt oder lokaler Werkzeugpfad in der Ausgabe"
    clean = re.sub(r"\\+", "/", data)
    if re.search(forbidden, clean):
        raise ValueError(message)
    for host in re.findall(r"(?i)https?://(\[[^\]]+\]|[\w.-]+)", clean):
        host = host.strip("[]").lower().rstrip(".")
        if ("." not in host and ":" not in host) or host.endswith(
            (".local", ".localhost", ".internal", ".lan", ".home.arpa")
        ):
            raise ValueError(message)
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            continue
        if not address.is_global:
            raise ValueError(message)
