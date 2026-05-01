"""Load Netscape-format cookies.txt and convert to Playwright cookie dicts."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable


def _matches(domain: str, wanted: Iterable[str]) -> bool:
    d = domain.lstrip(".").lower()
    return any(d == w or d.endswith("." + w) for w in wanted)


def load_netscape_cookies(
    path: str | Path,
    domains: Iterable[str] = ("chatgpt.com", "openai.com", "oaistatic.com", "oaiusercontent.com"),
) -> list[dict]:
    """Parse a Netscape cookies.txt and return Playwright-compatible cookies
    filtered to the given domains. Cookies with no expiry (session cookies) use
    expires=-1; Playwright treats that as session-only.
    """
    cookies: list[dict] = []
    text = Path(path).read_text(encoding="utf-8", errors="ignore")

    for raw in text.splitlines():
        line = raw.strip()
        http_only = False
        if line.startswith("#HttpOnly_"):
            http_only = True
            line = line[len("#HttpOnly_"):]
        if not line or line.startswith("#"):
            continue

        parts = line.split("\t")
        if len(parts) < 7:
            continue

        domain, include_sub, path_, secure, expires, name, value = parts[:7]

        if not _matches(domain, domains):
            continue

        try:
            expires_i = int(expires)
        except ValueError:
            expires_i = -1

        cookie = {
            "name": name,
            "value": value,
            "domain": domain,
            "path": path_ or "/",
            "secure": secure.upper() == "TRUE",
            "httpOnly": http_only,
            "sameSite": "Lax",
        }
        if expires_i > 0:
            cookie["expires"] = expires_i

        cookies.append(cookie)

    return cookies
