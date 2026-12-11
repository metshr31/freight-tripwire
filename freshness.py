"""Strict publication-time checks. Discovery time is never publication time."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import re
from urllib.parse import urlsplit, urljoin

from bs4 import BeautifulSoup


def timestamp(value):
    value = str(value or "").strip()
    # A calendar date has no trustworthy hour. Naive times are also ambiguous.
    if not re.search(r"\d{1,2}:\d{2}", value):
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            result = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    if result.tzinfo is None or result.utcoffset() is None:
        return None
    return result.astimezone(timezone.utc)


def verdict(item, minutes=120, at=None):
    if minutes == 0:  # Explicit opt-out used by unrelated isolated unit fixtures.
        return "fresh"
    published = timestamp(item.get("published"))
    if published is None:
        return "unverified_publication_time"
    age = ((at or datetime.now(timezone.utc)) - published).total_seconds()
    if age < -300:
        return "future_publication_time"
    return "fresh" if age <= minutes * 60 else "stale"


def publication_from_page(payload, target_url=None, *, allow_date_only=False):
    """Use explicit publisher timestamps, never footer dates or dateModified."""
    def usable(value):
        if timestamp(value):
            return True
        if allow_date_only and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value or "")):
            try:
                datetime.fromisoformat(value)
                return True
            except ValueError:
                pass
        return False

    soup = BeautifulSoup(payload, "html.parser")
    for selector in ['meta[property="article:published_time"]', 'meta[name="datePublished"]',
                     'meta[itemprop="datePublished"]', 'time[itemprop="datePublished"][datetime]']:
        tag = soup.select_one(selector)
        if tag:
            value = tag.get("content") or tag.get("datetime")
            if usable(value):
                return value
    def same_document(value):
        if not target_url or not value:
            return True
        if isinstance(value, dict):
            value = value.get("@id") or value.get("url")
        if not isinstance(value, str):
            return False
        return urljoin(target_url, value).split("#")[0].rstrip("/") == target_url.split("#")[0].rstrip("/")
    def find(node):
        if isinstance(node, dict):
            # Only dated editorial documents, not an Organization's founding date.
            types = node.get("@type", [])
            types = [types] if isinstance(types, str) else types
            if any(t in {"Article", "NewsArticle", "BlogPosting", "Report", "TechArticle"} for t in types):
                if not same_document(node.get("url") or node.get("mainEntityOfPage") or node.get("@id")):
                    return None
                value = node.get("datePublished")
                if usable(value):
                    return value
            for key, value in node.items():
                if key in {"relatedLink", "isRelatedTo", "mentions", "itemListElement", "hasPart"}:
                    continue
                match = find(value)
                if match:
                    return match
        elif isinstance(node, list):
            for value in node:
                match = find(value)
                if match:
                    return match
        return None
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            value = find(json.loads(script.string or script.get_text()))
            if value:
                return value
        except (ValueError, TypeError):
            continue
    return None


def stg_notice_time(payload, target_url):
    """Read exact first-party notice WebPage metadata, not archive or featured items."""
    def identity(url):
        if not isinstance(url, str):
            return None
        p = urlsplit(url)
        if (p.scheme != "https" or p.netloc.lower() != "www.stgusa.com" or p.query or p.fragment
                or not re.fullmatch(r"/alerts/[a-z0-9]+(?:-[a-z0-9]+)*/?", p.path)):
            return None
        return p.path.rstrip("/")

    expected = identity(target_url)
    if expected is None:
        return None
    soup = BeautifulSoup(payload, "html.parser")
    canonicals = soup.select('link[rel="canonical"]')
    if len(canonicals) != 1 or identity(canonicals[0].get("href")) != expected:
        return None
    values = set()
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            root = json.loads(script.string or script.get_text())
        except (ValueError, TypeError):
            continue
        if not isinstance(root, dict):
            continue
        graph = root.get("@graph")
        nodes = [root] + (graph if isinstance(graph, list) else [])
        for node in nodes:
            if not isinstance(node, dict):
                continue
            types = node.get("@type")
            if types != "WebPage" and (not isinstance(types, list) or "WebPage" not in types):
                continue
            identifiers = [node[k] for k in ("url", "@id") if k in node]
            if not identifiers or any(identity(value) != expected for value in identifiers):
                continue
            published = timestamp(node.get("datePublished"))
            if published is not None:
                values.add(published)
    if len(values) == 1:
        return values.pop().isoformat()
    return None


def resolve(item, fetch, allowed_hosts, *, allow_date_only=False, schema=None):
    url = item.get("link", "")
    # A homepage's own publication date does not date each inline notice on it.
    if url.rstrip("/") == item.get("source", "").rstrip("/"):
        return False
    host = urlsplit(url).netloc.lower().removeprefix("www.")
    if host not in allowed_hosts or urlsplit(url).path.lower().endswith((".pdf", ".zip")):
        return False
    try:
        payload = fetch(url, timeout=4, attempts=1)
        if schema == "stg_alert_webpage":
            value = stg_notice_time(payload, url)
        elif schema is None:
            value = publication_from_page(payload, url, allow_date_only=allow_date_only)
        else:
            return False
    except Exception:
        return False
    if value:
        item["published"] = value
        item["publication_time_basis"] = ("canonical STG WebPage.datePublished" if schema
                                          else "publisher metadata on original page")
        return True
    return False
