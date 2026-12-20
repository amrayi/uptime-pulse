import ipaddress
import re
import socket
from urllib.parse import urlsplit

from fastapi import HTTPException


def parse_host_port(target: str, default_port: int, require_port: bool = False) -> tuple[str, int]:
    value = target if "://" in target else f"//{target}"
    parsed = urlsplit(value)
    if require_port and parsed.scheme:
        raise ValueError("TCP targets must use host:port format, not a URL")
    if parsed.scheme and parsed.scheme not in {"https", "http"}:
        raise ValueError("Only HTTP(S) URLs are supported for SSL targets")
    if not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Target must contain a valid hostname")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Target port must be between 1 and 65535") from exc
    if require_port and port is None:
        raise ValueError("TCP targets must use host:port format")
    if port is None:
        port = default_port
    if not 1 <= port <= 65535:
        raise ValueError("Target port must be between 1 and 65535")
    return parsed.hostname, port


def validate_dns_name(target: str) -> str:
    name = target.rstrip(".")
    if len(name) > 253 or not name or "://" in name or "/" in name:
        raise ValueError("DNS target must be a hostname")
    labels = name.split(".")
    if any(
        not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
        for label in labels
    ):
        raise ValueError("DNS target is not a valid hostname")
    return name


def assert_public_host(
    hostname: str, port: int, allow_private: bool = False, allow_unresolved: bool = False
) -> None:
    if allow_private:
        return
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(hostname, port)}
    except socket.gaierror as exc:
        if allow_unresolved:
            return
        raise HTTPException(status_code=422, detail="Target hostname cannot be resolved") from exc
    for address in addresses:
        if not ipaddress.ip_address(address).is_global:
            raise HTTPException(
                status_code=422, detail="Private, local, and reserved targets are blocked"
            )


def guard_monitor_target(
    monitor_type: str,
    target: str,
    allow_private: bool = False,
    allow_unresolved: bool = False,
) -> None:
    if monitor_type == "http":
        parsed = urlsplit(target)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise HTTPException(status_code=422, detail="Target must be an HTTP(S) URL")
        hostname = parsed.hostname
        try:
            port = parsed.port
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Target port is invalid") from exc
        port = port or (443 if parsed.scheme == "https" else 80)
    elif monitor_type == "ssl":
        hostname, port = parse_host_port(target, 443)
    elif monitor_type == "tcp":
        hostname, port = parse_host_port(target, 0, require_port=True)
    elif monitor_type == "dns":
        hostname = validate_dns_name(target)
        port = 53
    else:
        raise HTTPException(status_code=422, detail="Unsupported monitor type")
    assert_public_host(hostname, port, allow_private, allow_unresolved)


def assert_public_http_target(
    target: str, allow_private: bool = False, allow_unresolved: bool = False
) -> None:
    guard_monitor_target("http", target, allow_private, allow_unresolved)
