"""Proxy resolution for Telegram and Instagram.

Direct MTProto (TCP to 149.154.x.x / 91.108.x.x) is blocked by some ISPs while
the official apps keep working — they honour the Windows system proxy. This
module finds that proxy so Telethon can use it too.

`resolve_proxy` maps the `providers.telegram.proxy` setting to what Telethon's
`proxy=` parameter takes (a python-socks style dict):

    ""                                  -> the Windows system proxy, if one is
                                           enabled (WinINET registry); else direct
    "none"                              -> force direct even with a system proxy
    "socks5://[user:pass@]host:port"    -> explicit proxy; socks4:// and
    "http://host:port"                     http:// work too

No relative imports on purpose: telegram_login.py imports this as a top-level
module, providers/telegram.py as `from ..proxy import resolve_proxy`.
"""

from __future__ import annotations

import urllib.parse
import urllib.request
from typing import Optional


def _windows_proxy_servers() -> dict[str, str]:
    """Read the current user's manual WinINET proxy settings."""
    try:
        import winreg
    except ImportError:          # not on Windows
        return {}
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        ) as key:
            enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            if not enabled:
                return {}
            server, _ = winreg.QueryValueEx(key, "ProxyServer")
    except OSError:
        return {}
    if "=" not in server:
        return {"http": server.strip(), "https": server.strip()}
    entries = {}
    for entry in server.split(";"):
        name, _, value = entry.partition("=")
        if value.strip():
            entries[name.strip().lower()] = value.strip()
    return entries


def _windows_system_proxy() -> Optional[dict]:
    # MTProto prefers SOCKS5, then falls back to HTTP CONNECT.
    entries = _windows_proxy_servers()
    for scheme, ptype in (("socks", "socks5"), ("https", "http"), ("http", "http")):
        if entries.get(scheme):
            return _addr(entries[scheme], ptype)
    return None


def https_proxy_url(setting: str, host: str) -> Optional[str]:
    """Return a requests proxy URL. WinINET's https= is usually HTTP CONNECT."""
    address = (setting or "").strip()
    if address.lower() in ("none", "off", "direct"):
        return None
    scheme = "socks5h"
    if not address:
        entries = _windows_proxy_servers()
        address = entries.get("https") or entries.get("socks")
        if not address or urllib.request.proxy_bypass(host):
            return None
        if entries.get("https"):
            scheme = "http"

    # Resolve the API hostname at the proxy, even if local DNS is blocked.
    if "://" not in address:
        address = f"{scheme}://{address}"
    try:
        parsed = urllib.parse.urlsplit(address)
        scheme = {"socks5": "socks5h", "socks4": "socks4a"}.get(
            parsed.scheme, parsed.scheme)
        if (scheme not in ("http", "https", "socks5h", "socks4a")
                or not parsed.hostname or not parsed.port):
            raise ValueError
    except ValueError:
        # A proxy URL may contain credentials.
        raise ValueError("invalid HTTPS proxy setting (expected scheme://host:port)") from None
    return parsed._replace(scheme=scheme).geturl()


def _addr(hostport: str, ptype: str) -> Optional[dict]:
    host, _, port = hostport.strip().rpartition(":")
    if not host or not port.isdigit():
        return None
    return {"proxy_type": ptype, "addr": host, "port": int(port)}


def resolve_proxy(setting: str) -> Optional[dict]:
    """Settings value -> Telethon proxy dict, or None for a direct connection.
    Raises ValueError on an explicit value that doesn't parse — a typo should
    surface in the log, not silently fall back to direct."""
    s = (setting or "").strip()
    if s.lower() in ("none", "off", "direct"):
        return None
    if not s:
        return _windows_system_proxy()
    u = urllib.parse.urlparse(s if "://" in s else "socks5://" + s)
    ptype = {"socks5": "socks5", "socks4": "socks4",
             "http": "http", "https": "http"}.get(u.scheme)
    if not ptype or not u.hostname or not u.port:
        raise ValueError(f"unparseable proxy setting: {s!r}")
    d = {"proxy_type": ptype, "addr": u.hostname, "port": u.port}
    if u.username:
        d["username"] = u.username
        d["password"] = u.password or ""
    return d
