import ipaddress
import socket
from urllib.parse import urlsplit

from fastapi import HTTPException


def assert_public_http_target(
    target: str, allow_private: bool = False, allow_unresolved: bool = False
) -> None:
    parsed = urlsplit(target)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(status_code=422, detail="Target must be an HTTP(S) URL")
    if allow_private:
        return
    try:
        addresses = {
            item[4][0]
            for item in socket.getaddrinfo(
                parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)
            )
        }
    except socket.gaierror as exc:
        if allow_unresolved:
            return
        raise HTTPException(status_code=422, detail="Target hostname cannot be resolved") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global:
            raise HTTPException(
                status_code=422, detail="Private, local, and reserved targets are blocked"
            )
