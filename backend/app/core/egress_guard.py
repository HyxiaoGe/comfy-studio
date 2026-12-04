from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


class EgressBlockedError(PermissionError):
    """Raised when lan_only mode blocks outbound requests to public endpoints."""


def is_private_or_internal_host(host: str) -> bool:
    clean = (host or "").strip().lower()
    if not clean:
        return False
    if clean in ("localhost", "host.docker.internal"):
        return True
    # Single-label Docker internal service names (e.g. comfy-studio-minio, postgres, middleware-redis)
    if "." not in clean and ":" not in clean:
        return True
    if clean.endswith(".local") or clean.endswith(".lan") or clean.endswith(".internal"):
        return True

    try:
        ip = ipaddress.ip_address(clean)
        return bool(ip.is_loopback or ip.is_private or ip.is_link_local)
    except ValueError:
        pass

    # If hostname has dots, resolve its A/AAAA records and verify ALL are private/loopback
    try:
        infos = socket.getaddrinfo(clean, None)
    except socket.gaierror:
        return False

    if not infos:
        return False

    for info in infos:
        sockaddr = info[4]
        addr_str = sockaddr[0]
        try:
            ip = ipaddress.ip_address(addr_str)
            if not (ip.is_loopback or ip.is_private or ip.is_link_local):
                return False
        except ValueError:
            return False
    return True


def assert_url_allowed_for_mode(url: str, network_mode: str) -> None:
    """Enforce zero-egress policy when network_mode == 'lan_only'."""
    if network_mode == "online":
        return
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if not is_private_or_internal_host(host):
        raise EgressBlockedError(
            f"当前系统处于「局域网不出网模式 (lan_only)」，已物理拦截对外部端点 '{host}' 的访问。"
            "如需使用云端 API 或公网算力，请在顶栏切换至「联网增强模式」。"
        )
