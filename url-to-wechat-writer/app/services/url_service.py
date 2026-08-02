import ipaddress
import re
import hashlib
from urllib.parse import urlparse, urlunparse
from typing import Optional


# Dangerous URL patterns
_DANGEROUS_LOCALHOST_PATTERNS = [
    r"^localhost", r"^127\.", r"^0\.0\.0\.0",
    r"^10\.", r"^172\.(1[6-9]|2\d|3[01])\.", r"^192\.168\.", r"^169\.254\.",
]

_FORBIDDEN_PROTOCOLS = {"file", "ftp", "javascript", "data"}


def normalize_url(url: str) -> str:
    url = url.strip()
    if not re.match(r"^[a-zA-Z]+://", url):
        url = "https://" + url
    parsed = urlparse(url)
    # Remove fragment
    new = parsed._replace(fragment="", query="")
    result = urlunparse(new)
    # Remove trailing slash
    result = result.rstrip("/")
    return result


def detect_source_type(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    host_lower = host.lower()
    if host_lower in ("twitter.com", "x.com") or host_lower.endswith(".twitter.com"):
        return "twitter"
    if host_lower == "github.com" or host_lower.endswith(".github.com"):
        return "github"
    return "blog"


def is_safe_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    if parsed.hostname is None:
        return False
    host = parsed.hostname.lower()
    for pat in _DANGEROUS_LOCALHOST_PATTERNS:
        if re.match(pat, host):
            return False
    # Check private IP range via ipaddress
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False
    except ValueError:
        pass
    return True


def url_hash(raw_url: str) -> str:
    normalized = normalize_url(raw_url)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def parse_github_url(url: str) -> dict:
    """Parse GitHub URL and return structured components."""
    parsed = urlparse(normalize_url(url))
    path_parts = [p for p in parsed.path.split("/") if p]
    result: dict = {"url_type": "repo", "owner": "", "repo": ""}

    if len(path_parts) >= 2:
        result["owner"] = path_parts[0]
        result["repo"] = path_parts[1]

    if len(path_parts) >= 4 and path_parts[2] == "issues":
        result["url_type"] = "issue"
        result["issue_number"] = path_parts[3]
    elif len(path_parts) >= 4 and path_parts[2] == "releases" and path_parts[3] == "tag":
        result["url_type"] = "release"
        result["release_tag"] = path_parts[4] if len(path_parts) > 4 else ""
    elif len(path_parts) >= 4 and path_parts[2] == "blob":
        result["url_type"] = "blob"
        result["path"] = "/".join(path_parts[3:])

    return result
