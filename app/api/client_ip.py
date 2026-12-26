"""The address that the limits count by."""

import ipaddress

from fastapi import Request

from app.config import settings


def get_client_ip(request: Request) -> str:
    """The user's address, or the /64 network of an IPv6 address: one home has all of it.

    Anyone can send an X-Forwarded-For header. Every proxy adds the address it saw at the
    end, so only the last TRUSTED_PROXIES entries can be believed.
    """
    address = request.client.host if request.client else "unknown"
    entries = [entry.strip() for value in request.headers.getlist("x-forwarded-for") for entry in value.split(",")]
    candidates = [address]
    if 0 < settings.TRUSTED_PROXIES <= len(entries):
        candidates.insert(0, entries[-settings.TRUSTED_PROXIES])

    for candidate in candidates:
        try:
            ip = ipaddress.ip_address(candidate)
        except ValueError:
            continue
        if ip.version == 4:
            return str(ip)
        return str(ip.ipv4_mapped or ipaddress.ip_network((ip, 64), strict=False))
    return "unknown"
