"""Tripwire source, destination and provenance checks (no network on import)."""
import ipaddress
import re
import socket
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

DENIED_HOSTS = frozenset({"freightwaves.com", "gosonar.com"})
DENIED_SOURCE = re.compile(r"\b(?:freight[ -]?waves|gosonar|sonar)\b", re.I)
OUTPUT_QUERY_KEYS = re.compile(r"(?i)(?:token|secret|password|signature|session|api[_-]?key|auth|credential)|^key$")
REDIRECT_KEYS = frozenset({"url", "u", "target", "redirect", "redirect_url", "redirect_uri",
                           "destination", "dest", "next", "continue", "to", "r", "q"})


class ExcludedSource(RuntimeError):
    """An explicit source/destination exclusion, not a source outage."""


def _globally_addressable(host):
    if not host or host.rstrip(".").lower().endswith(
            (".localhost", ".local", ".internal", ".test", ".invalid")):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host.rstrip(".")


def public_url(value):
    try:
        url = urlsplit(value)
        return (url.scheme.lower() in {"http", "https"} and _globally_addressable(url.hostname)
                and not url.username and not url.password
                and not any(OUTPUT_QUERY_KEYS.search(key) for key in parse_qs(url.query, keep_blank_values=True)))
    except (AttributeError, TypeError, ValueError):
        return False


def excluded_url(value, depth=0):
    if not isinstance(value, str) or not value:
        return False
    try:
        url = urlsplit(value if "://" in value or value.startswith("//") else "//" + value)
        host = (url.hostname or "").lower().rstrip(".")
        if any(host == domain or host.endswith("." + domain) for domain in DENIED_HOSTS):
            return True
        if depth < 3:
            return any(excluded_url(target, depth + 1)
                       for key, values in parse_qs(url.query).items()
                       if key.casefold() in REDIRECT_KEYS for target in values)
    except ValueError:
        pass
    return False


def excluded_entry(entry):
    return any(excluded_url(entry.get(field)) for field in
               ("link", "resolved_url", "source", "feed_url")) or any(
        DENIED_SOURCE.search(entry.get(field) or "")
        for field in ("source", "primary_source_id", "discovery_name")
    )


def require_allowed(url):
    if excluded_url(url):
        raise ExcludedSource("Excluded publisher URL")
    return url


def checked_network_url(value):
    require_allowed(value)
    if not public_url(value):
        raise ValueError("Destination is not a public HTTP URL")
    parts = urlsplit(value)
    if parts.port not in (None, 80, 443):
        raise ValueError("Unexpected article port")
    addresses = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80),
                                   type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ValueError("Article hostname did not resolve exclusively to public IP addresses")
    return value


class _RedirectPolicy(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        checked_network_url(newurl)
        redirect = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirect is not None and req.get_method() == "HEAD":
            redirect.method = "HEAD"
        return redirect


def final_destination(url, user_agent, timeout=5):
    """Check article redirects without downloading article bodies."""
    checked_network_url(url)
    opener = build_opener(_RedirectPolicy())
    for method in ("HEAD", "GET"):
        headers = {"User-Agent": user_agent}
        if method == "GET":
            headers["Range"] = "bytes=0-0"
        try:
            with opener.open(Request(url, headers=headers, method=method), timeout=timeout) as response:
                target = require_allowed(response.geturl())
                if not public_url(target):
                    raise ValueError("Final article link is not a public HTTP URL")
                return target
        except HTTPError as exc:
            require_allowed(exc.geturl())
            if method != "HEAD" or exc.code not in (403, 405, 501):
                raise
            exc.close()
    raise RuntimeError("Article destination could not be verified")
