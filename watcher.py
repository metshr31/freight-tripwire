#!/usr/bin/env python3
"""Freight Tripwire: lightweight, auditable freight leads (not a verification engine)."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.header import Header
import hashlib
import http.client
import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from primary import html_items as primary_html_items, decorate as decorate_primary, inline_items, document_items, central_items, notice_items, lazaro_items

from freshness import verdict as freshness_verdict, timestamp as publication_timestamp, resolve as resolve_publication_time

import quarantine
import port_operations
import ep724_monitor
import sec_filings
import federal_register as fr
import doj_freight as doj
import court_freight as court
import court_filings
import texas_case
import policy_watch as policy
import freightfiles as ff
import freightfiles_review as ff_review
import usdot_freight as usdot
from maritime_relevance import has_global_maritime_nexus, is_global_maritime_report
from publisher_policy import DENIED_SOURCE, ExcludedSource, excluded_entry, final_destination, public_url, require_allowed
from research_output import remember_research_item, research_items

BASE = Path(__file__).resolve().parent
STATE_FILE = BASE / "seen_items.json"
HEALTH_FILE = BASE / "health.json"
LOG_FILE = BASE / "alerts.jsonl"
WATCHLIST_FILE = BASE / "watchlist.json"
MAX_SEEN = 100000
MAX_ALERTS_PER_RUN = 20
LOG = logging.getLogger("freight-tripwire")
UTC = timezone.utc
USER_AGENT = "FreightTripwire/1.1 (news monitoring; public sources)"
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
BROWSER_HEADERS = {
    "User-Agent": BROWSER_USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/rss+xml,application/atom+xml;q=0.8,*/*;q=0.7",
    "Accept-Language": "en-US,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
    "Cache-Control": "no-cache",
}


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def load_json(path: Path, fallback):
    if not path.exists():
        return fallback
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def atomic_save(path: Path, data):
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False, sort_keys=True)
        stream.write("\n")
    temp.replace(path)


def _fetch_curl_cffi(url: str, timeout=23, data=None, headers=None):
    try:
        from curl_cffi import requests as cffi_requests
    except ImportError:
        return None
    kwargs = {
        "impersonate": "chrome",
        "timeout": timeout,
        "headers": headers or {},
    }
    if data is not None:
        resp = cffi_requests.post(url, data=data, **kwargs)
    else:
        resp = cffi_requests.get(url, **kwargs)
    require_allowed(resp.url)
    if resp.status_code >= 400:
        raise urllib.error.HTTPError(url, resp.status_code, f"HTTP {resp.status_code}", resp.headers, None)
    raw = resp.text[:7_000_000]
    if url.startswith(doj.API + "?") and not raw.lstrip().startswith("{"):
        LOG.warning("DOJ API unexpected response: status=%s host=%s content_type=%s decoded_chars=%d",
                    resp.status_code, urllib.parse.urlsplit(resp.url).hostname,
                    resp.headers.get("Content-Type", "").split(";")[0][:80], len(raw))
    return raw


def fetch(url: str, sec=False, timeout=23, data=None, attempts=3, request_headers=None):
    require_allowed(url)
    # Explicit SEC contact is required by SEC access policy; configure via Actions secret.
    if sec:
        ua = os.environ.get("SEC_USER_AGENT", "").strip()
        if not ua:
            raise RuntimeError("SEC_USER_AGENT missing: configure the Actions secret")
        base_headers = {
            "User-Agent": ua,
            "Accept": "application/json, application/atom+xml, application/rss+xml, application/xml, text/html;q=0.9, */*;q=0.7",
            "Cache-Control": "no-cache",
        }
    else:
        base_headers = dict(BROWSER_HEADERS)
    cffi_headers = {**base_headers, **(request_headers or {})}
    urllib_headers = {**cffi_headers, "Accept-Encoding": "identity"}
    request = urllib.request.Request(url, data=data, headers=urllib_headers)
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                require_allowed(response.geturl())
                raw = response.read(7_000_000)
                if url.startswith(doj.API + "?") and not raw.lstrip().startswith(b"{"):
                    LOG.warning("DOJ API unexpected response: status=%s host=%s content_type=%s bytes=%d",
                                response.status, urllib.parse.urlsplit(response.geturl()).hostname,
                                response.headers.get_content_type(), len(raw))
                return raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            require_allowed(exc.geturl())
            if not sec and exc.code in (403, 429, 520):
                try:
                    cffi_body = _fetch_curl_cffi(url, timeout=timeout, data=data, headers=cffi_headers)
                    if cffi_body is not None:
                        return cffi_body
                except ExcludedSource:
                    raise
                except urllib.error.HTTPError as cffi_exc:
                    exc = cffi_exc
                except Exception:
                    pass
            if exc.code not in (429, 500, 502, 503, 504, 520) or attempt == attempts - 1:
                raise exc
        except http.client.HTTPException:
            if not sec:
                try:
                    cffi_body = _fetch_curl_cffi(url, timeout=timeout, data=data, headers=cffi_headers)
                    if cffi_body is not None:
                        return cffi_body
                except ExcludedSource:
                    raise
                except urllib.error.HTTPError as cffi_exc:
                    if cffi_exc.code not in (429, 500, 502, 503, 504, 520) or attempt == attempts - 1:
                        raise cffi_exc
                except Exception:
                    pass
            if attempt == attempts - 1:
                raise
        except (TimeoutError, urllib.error.URLError):
            if attempt == attempts - 1:
                raise
        time.sleep(min(8, 2 ** attempt))
    raise RuntimeError("Fetch retries exhausted")


def normal(text: str):
    return re.sub(r"\s+", " ", BeautifulSoup(text or "", "html.parser").get_text(" ")).strip()


def matcher(phrases):
    terms = [re.escape(t).replace(r"\ ", r"\s+") for t in phrases if t.strip()]
    return re.compile(r"(?<![\w])(?:" + "|".join(sorted(terms, key=len, reverse=True)) + r")(?![\w])", re.I) if terms else re.compile(r"(?!)")


def canonical_url(url: str):
    u = urllib.parse.urlsplit(url)
    q = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
    q = [(k, v) for k, v in q if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")]
    return urllib.parse.urlunsplit((u.scheme.lower(), u.netloc.lower(), u.path.rstrip("/"), urllib.parse.urlencode(q), ""))


def item_key(entry):
    link = entry.get("link", "")
    if entry.get("fr_document_number") and entry.get("fr_pass"):
        return "fr:" + entry["fr_document_number"] + ":" + entry["fr_pass"]
    if entry.get("fmc_document_number"):
        return "fmc:" + entry["fmc_document_number"]
    # The Board's actual IDs allow the same filing/decision discovered from
    # both Docket Yard and the official STB pages to collapse to one alert.
    m = re.search(r"/(filing|decision)/(\d{4,})", link, re.I)
    if not m and entry.get("stb_kind") and entry.get("stb_id"):
        return f"stb:{entry['stb_kind']}:{entry['stb_id']}"
    if m:
        return f"stb:{m.group(1).lower()}:{m.group(2)}"
    seed = entry.get("primary_item_id") or canonical_url(link) or entry.get("title", "") + "|" + entry.get("published", "")
    if entry.get("revision"):
        seed += "|revision:" + entry["revision"]
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def issuer_title_key(entry):
    """An extra short-window fingerprint for opt-in cross-posted releases."""
    group = entry.get("title_dedupe_group")
    if not group:
        return None
    # Split letters and digits from punctuation without changing the stored headline.
    title = " ".join(re.findall(r"[^\W_]+", (entry.get("title") or "").casefold()))
    if not title:
        return None
    return hashlib.sha256((group + "|" + title).encode("utf-8")).hexdigest()[:24]


TRANSPORT_CANADA_ATOM = "https://api.io.canada.ca/io-server/gc/news/en/v2?atomtitle=Transport+Canada&dept=departmentoftransport&format=atom&orderBy=desc&pick=50&publishedDate%3E=2021-07-23&sort=publishedDate"


def rss_items(payload, source):
    """Parse RSS 2 / RDF RSS / Atom without assuming one feed vendor's layout."""
    root = ET.fromstring(payload)
    entries = []
    for node in root.iter():
        local = node.tag.rsplit("}", 1)[-1]
        if local not in ("item", "entry"):
            continue
        fields = {}
        for child in node:
            name = child.tag.rsplit("}", 1)[-1]
            if name == "link":
                # Atom uses href; RSS usually has link text.
                val = child.attrib.get("href", "") or (child.text or "")
                if val and (child.attrib.get("rel", "alternate") == "alternate" or "link" not in fields):
                    fields[name] = val
            elif name not in fields:
                fields[name] = "".join(child.itertext())
        entry = {
            "title": normal(fields.get("title", "")),
            "link": (fields.get("link", "") or fields.get("guid", "") or fields.get("id", "")).strip(),
            "summary": normal(fields.get("description", "") or fields.get("summary", "") or fields.get("content", ""))[:1200],
            "published": fields.get("pubDate", "") or fields.get("published", "")
                         or (fields.get("updated", "") if local == "entry" and (
                             sec_filings.sec_host(source) or
                             (source == TRANSPORT_CANADA_ATOM and normal(fields.get("author", "")) == "Transport Canada")
                         ) else ""),
            "source": source,
            "community": any(p in source.lower() for p in ("reddit.com", "truckingboards.com")),
        }
        if entry["title"] or entry["link"]:
            entries.append(entry)
    if not entries:
        raise ValueError("No RSS/Atom entries found (check feed validity and endpoint)")
    return entries


FMC_PI_URL = "https://www.federalregister.gov/api/v1/public-inspection-documents/current.json"
FMC_RSS_URL = "https://www.federalregister.gov/api/v1/documents.rss?conditions%5Bagencies%5D%5B%5D=federal-maritime-commission"


def fmc_inspection_items(payload, source=FMC_PI_URL):
    """Use official filing time, not the future scheduled publication date."""
    data = json.loads(payload)
    count = data.get("count")
    rows = data.get("results", [] if count == 0 else None)
    if not isinstance(count, int) or not isinstance(rows, list) or count != len(rows):
        raise ValueError("Incomplete or malformed Federal Register public inspection response")
    entries = []
    for row in rows:
        if not any(a.get("slug") == "federal-maritime-commission" for a in row.get("agencies", [])):
            continue
        number = row.get("document_number", "")
        title = normal(row.get("title", ""))
        filed = row.get("filed_at", "")
        pdf = row.get("pdf_url", "")
        raw = row.get("raw_text_url", "")
        if (not re.fullmatch(r"\d{4}-\d{5}", number) or not title or not publication_timestamp(filed)
                or pdf != "https://public-inspection.federalregister.gov/" + number + ".pdf"):
            raise ValueError("Invalid FMC public inspection document metadata")
        summary = ""
        # Fetch only this agency's official narrative; reject unrelated URL paths.
        parsed = urllib.parse.urlsplit(raw)
        if (parsed.scheme == "https" and parsed.netloc == "www.federalregister.gov"
                and re.fullmatch(r"/public-inspection/raw_text/(?:\d+/)+\d+\.txt", parsed.path)
                and not parsed.query and not parsed.fragment):
            summary = normal(fetch(raw, timeout=12, attempts=1))[:1400]
        entries.append({"title": title, "summary": summary, "link": pdf, "source": source,
                        "published": filed, "publication_time_basis": "Federal Register public inspection filed_at",
                        "fmc_document_number": number, "fmc_regulatory": True})
    return entries


def fmc_rss_items(payload, source=FMC_RSS_URL):
    items = rss_items(payload, source)
    for item in items:
        match = re.search(r"/documents/\d{4}/\d{2}/\d{2}/(\d{4}-\d{5})(?:/|$)", item["link"])
        if match:
            item["fmc_document_number"] = match.group(1)
        item["fmc_regulatory"] = True
        # The published-document RSS issue timestamp is midnight Eastern, not
        # a measured public availability time. Keep it date-only for freshness.
        stamp = publication_timestamp(item["published"])
        if stamp and stamp.minute == 0 and stamp.hour in (4, 5):
            item["published"] = stamp.date().isoformat()
    return items


def businesswire_items(payload, source):
    """Read public release cards after retirement of the supplied RSS channel."""
    soup = BeautifulSoup(payload, "html.parser")
    entries = []
    seen_links = set()
    for anchor in soup.select('a[href*="/news/home/"]'):
        heading = anchor.find(["h2", "h3"])
        if not heading:
            continue
        link = urllib.parse.urljoin(source, anchor["href"])
        if link in seen_links:
            continue
        seen_links.add(link)
        summary = anchor.parent.select_one(".rich-text")
        entries.append({"title": normal(heading.get_text(" ")),
                        "link": link,
                        "summary": normal(summary.get_text(" "))[:1200] if summary else "",
                        "published": "", "source": source, "community": False})
    if not entries:
        raise ValueError("Business Wire page has no release cards (check page layout/access)")
    return entries


def load_official_stb(url):
    """Load the same public table endpoint used by STB's site (latest 500 records)."""
    payload = fetch(url)
    soup = BeautifulSoup(payload, "html.parser")
    table = soup.select_one("table.stb-ajax-table")
    if table:
        params = {"action": table.get("data-stb-action", ""),
                  "_ajax_nonce": table.get("data-stb-nonce", ""),
                  "page": 1, "per-page": 500, "sort_by": "sortDate", "sort_order": "desc"}
        if not params["action"] or not params["_ajax_nonce"]:
            raise ValueError("STB table endpoint metadata missing")
        endpoint = urllib.parse.urljoin(url, "/wp-admin/admin-ajax.php")
        response = json.loads(fetch(
            endpoint,
            data=urllib.parse.urlencode(params).encode(),
            request_headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": url},
        ))
        data = response.get("data", {})
        if not response.get("success") or not isinstance(data, dict) or not data.get("rows"):
            raise ValueError("STB dynamic table endpoint returned no rows")
        table.find("tbody").replace_with(BeautifulSoup("<tbody>" + data["rows"] + "</tbody>", "html.parser"))
        payload = str(soup)
    return official_stb_items(payload, url)


def official_stb_items(payload, source):
    soup = BeautifulSoup(payload, "html.parser")
    kind = "decision" if "/decisions/" in source else "comment" if "environmental-comments" in source else "filing"
    entries = []
    headers = [normal(th.get_text(" ")).lower() for th in soup.select("thead th")]
    id_heading = "decision id" if kind == "decision" else "comment id" if "environmental-comments" in source else "filing id"
    for tr in soup.select("tr"):
        cells = tr.find_all("td")
        if len(cells) < 4:
            continue
        row_text = normal(tr.get_text(" "))
        if not re.search(r"\bFD[_\s-]*36873(?!\d)", row_text, re.I):
            continue
        attach = tr.find("a", href=re.compile(r"\.pdf(?:\?|$)", re.I))
        # Filing ID is column 3; decisions/comments use column 2. Never
        # scan the docket column, whose 36873 can look like a record ID.
        id_column = headers.index(id_heading) if id_heading in headers else (2 if "/filings/" in source else 1)
        ident = None
        if len(cells) > id_column:
            match = re.fullmatch(r"\s*(\d{5,7})\s*", cells[id_column].get_text(" "))
            if match:
                ident = match.group(1)
        if not ident and attach:
            match = re.search(r"/(\d{5,7})\.pdf(?:\?|$)", attach.get("href", ""), re.I)
            if match:
                ident = match.group(1)
        if not ident:
            continue
        link = urllib.parse.urljoin(source, attach.get("href", "")) if attach else source
        # Include filer / decision summary as context; never invent an interpretation.
        date_column = next((i for i, h in enumerate(headers) if "date" in h), 0)
        date = normal(cells[date_column].get_text(" "))
        title = f"STB FD 36873 {kind} {ident}: " + row_text
        entries.append({"title": title[:220], "summary": row_text[:900], "link": link,
                        "published": date, "source": source, "stb_kind": kind, "stb_id": ident})
    if not soup.find("table"):
        raise ValueError("Official STB page has no table (page/layout may have changed)")
    if not any(normal(td.get_text(" ")) for td in soup.select("table td")):
        raise ValueError("Official STB table has no loaded records; dynamic data endpoint required")
    return entries


def label_item(item, config):
    if excluded_entry(item):
        return None
    searchable = " ".join((item.get("title", ""), item.get("summary", ""), item.get("link", "")))
    text_exclusions = [term for term in config["exclude_terms"] if not DENIED_SOURCE.fullmatch(term)]
    if text_exclusions and matcher(text_exclusions).search(searchable):
        return None
    if item.get("fr_pass"):
        return fr.label(item)
    if item.get("source") == doj.API:
        return doj.label(item)
    if item.get("policy_kind"):
        return policy.label(item)
    if item.get("court_time_kind"):
        return court.label(item)
    if item.get("source") == ff.URL:
        return ff.label(item)
    if item.get("source") == usdot.URL:
        return usdot.label(item)
    if item.get("fmc_regulatory"):
        text = searchable.casefold()
        if re.search(r"performance review board|agency information collection|paperwork reduction act|privacy act|sunshine act", text):
            return None
        if re.search(r"investigat|enforcement|final rule|proposed rule|terminal operator|demurrage|detention|shipping act|ocean common carrier|notice of agreements filed|complaint and assignment|charge complaint|cease and desist|traffic mitigation", text):
            return ("P2", "Federal Maritime Commission", "PRIMARY SOURCE — " +
                    ("Federal Register public inspection" if item.get("publication_time_basis") else "Federal Register"))
        return None
    if item.get("sec_issuer") and sec_filings.sec_host(item["source"]):
        return ("P2", item["sec_issuer"], "SEC issuer filing — review contents")
    discovery = item.get("discovery_category")
    if discovery:
        headline = item.get("title", "")
        evidence = headline + " " + item.get("summary", "")
        urgent = matcher(config["priority_keywords"]).search(evidence)
        event = matcher(config["material_event_keywords"]).search(evidence)
        freight = matcher(config.get("freight_context_keywords", [])).search(evidence)
        company = matcher(config["companies"]).search(evidence)
        if is_global_maritime_report(item):
            if not has_global_maritime_nexus(item):
                return None
        elif not (freight or company) or not (urgent or event):
            return None
        name = company.group(0) if company else item.get("discovery_name", "Freight")
        if discovery == "community":
            if not urgent or not item.get("summary") or not item.get("link"):
                return None
            return ("TIP", name, "UNCONFIRMED LEAD — " + item["discovery_name"])
        labels = {"reported": "REPORTED NEWS", "official": "PRIMARY SOURCE", "market": "MARKET INTELLIGENCE"}
        return ("P1" if urgent else "P2", name, labels[discovery] + " — " + item["discovery_name"])
    if item.get("stb_kind"):
        level = "P1" if item["stb_kind"] == "decision" else "P2"
        return (level, "STB FD 36873", "Official STB")
    if "docketyard.org/d/FD-36873/feed" in item.get("source", ""):
        # A specific docket feed, never merely a search result.
        is_decision = "/decision/" in item.get("link", "")
        return ("P1" if is_decision else "P2", "STB FD 36873", "Docket Yard (verify at STB)")

    company = matcher(config["companies"]).search(searchable)
    urgent = matcher(config["priority_keywords"]).search(searchable)
    event = matcher(config["material_event_keywords"]).search(searchable)
    freight = matcher(config.get("freight_context_keywords", [])).search(searchable)
    if item.get("primary_company"):
        if item.get("require_freight_context") and not (freight or item.get("source_material_headline")):
            return None
        name = item["primary_company"]
        source_label = item.get("primary_source_label", "Official company source")
        headline = item.get("title", "")
        service = item.get("primary_role") == "service"
        if not service and re.search(r"^(?:how to\b|a guide to\b|the guide to\b|fleet recall campaigns:)", headline, re.I):
            return None
        headline_urgent = matcher(config["priority_keywords"]).search(headline)
        # News cards can contain unrelated neighboring text. Require the event
        # in the headline; service notices retain their body-level signals.
        if headline_urgent or (service and urgent):
            return ("P1", name, source_label)
        if service or item.get("source_material_headline") or matcher(config["material_event_keywords"]).search(headline):
            return ("P2", name, source_label)
        return None
    is_sec = sec_filings.sec_host(item.get("source", ""))
    if is_sec:
        # A verified issuer CIK is stronger than a company-name keyword. In
        # particular CN Healthy Food (1901203) is unrelated to CN Railway (16868).
        cik = sec_filings.filing_cik(item.get("link", ""))
        for issuer in config.get("sec_issuers", []):
            if cik and cik == issuer["cik"]:
                return ("P2", issuer["company"], "SEC filing — verified issuer CIK")
        # Never resolve either Canadian National alias by substring alone on
        # market-wide EDGAR. Retain other existing discovery coverage.
        cn_aliases = {"cn", "canadian national"}
        company = matcher([name for name in config["companies"] if name.casefold() not in cn_aliases]).search(item.get("title", ""))
    community = item.get("community", False)
    # Short/ambiguous names should not fire on, e.g., Amazon entertainment news.
    if company and company.group(0).casefold() in {x.casefold() for x in config.get("ambiguous_company_names", [])}:
        if not freight and not is_sec:
            return None
    if community:
        # Social/forum sources are tips, not confirmed facts. Require an event signal.
        if company and urgent and freight:
            return ("TIP", company.group(0), "UNVERIFIED community report")
        return None
    if is_sec:
        return ("P2", company.group(0), "SEC filing — review contents") if company else None
    if company and urgent:
        return ("P1", company.group(0), "Source document — verify")
    if company and event:
        return ("P2", company.group(0), "Source document — verify")
    # Government rules can affect the market without naming a watched company.
    is_reg = "federalregister.gov" in item.get("source", "")
    if is_reg and (urgent or event):
        return ("P2", "Federal Register", "Government notice")
    return None


def publish(title, message, link, priority=3, attempts=3):
    require_allowed(link)
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        raise RuntimeError("NTFY_TOPIC secret is not set")
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,128}", topic):
        raise RuntimeError("NTFY_TOPIC contains invalid characters")
    if link and urllib.parse.urlsplit(link).scheme not in ("https", "http"):
        link = ""
    headers = {
        "Title": title[:110] if title[:110].isascii() else Header(title[:110], "utf-8").encode(), "Priority": str(priority),
        "Tags": "warning" if priority >= 4 else "memo", "Content-Type": "text/plain; charset=utf-8"
    }
    if link:
        headers["Click"] = link
    request = urllib.request.Request("https://ntfy.sh/" + topic,
                                      data=message[:3800].encode("utf-8"), headers=headers, method="POST")
    for i in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                if not 200 <= response.status < 300:
                    raise RuntimeError(f"ntfy HTTP {response.status}")
                return
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            if i == attempts - 1:
                raise RuntimeError(f"ntfy delivery failed after {attempts} attempts: {exc}") from exc
            time.sleep(i + 1)


def log_delivery(entry, label):
    if excluded_entry(entry):
        return
    event = {"at_utc": now(), "priority": label[0], "tag": label[1],
             "title": entry["title"], "link": entry.get("link", ""),
             "source": entry["source"], "note": label[2],
             "published": entry.get("published", ""), "excerpt": entry.get("summary", "")[:500],
             "primary_source_id": entry.get("primary_source_id")}
    with LOG_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def expanded_sources(cfg):
    sources = [("docket:" + cfg["stb_docket_feed"], cfg["stb_docket_feed"], False)]
    sources.extend(sec_filings.issuer_sources(cfg.get("sec_issuers", [])))
    if cfg.get("federal_register_reconciliation"):
        sources.extend([("official:fr-public-inspection", fr.PI, False),
                        ("official:fr-daily-issue", fr.ISSUE, False)])
    if cfg.get("fmc_public_inspection"):
        sources.append(("official:fmc-public-inspection", FMC_PI_URL, False))
    if cfg.get("doj_freight_enforcement"):
        sources.append((doj.SOURCE_ID, doj.API, False))
    if cfg.get("federal_court_pilot"):
        sources.extend(court.sources())
    if cfg.get("new_court_filings_pilot"):
        sources.extend(court_filings.sources())
    if cfg.get("policy_watch_enabled"):
        sources.extend(policy.sources(cfg))
    if cfg.get("texas_highway_case_watch"):
        sources.append(texas_case.source())
    if cfg.get("ohio_court_pilot"):
        sources.append(court.ohio_source())
    if cfg.get("freightfiles_discovery"):
        sources.append((ff.SOURCE_ID,ff.URL,False))
    if cfg.get("usdot_freight_newsroom"):
        sources.append((usdot.SOURCE_ID, usdot.URL, False))
    for url in cfg["rss_feeds"]:
        if "sec.gov" in url:
            # Three overlapping pages reduce but cannot eliminate EDGAR coverage gaps.
            for start in (0, 100, 200):
                parsed = urllib.parse.urlsplit(url)
                query = dict(urllib.parse.parse_qsl(parsed.query))
                query["start"] = str(start)
                sources.append((f"sec:{start}", urllib.parse.urlunsplit((parsed.scheme, parsed.netloc,
                                parsed.path, urllib.parse.urlencode(query), parsed.fragment)), False))
        else:
            # A verified repaired feed may need a fresh ID after an obsolete manual hold.
            sources.append((cfg.get("rss_source_id_overrides", {}).get(url, url), url, False))
    for url in cfg.get("html_feeds", []):
        sources.append((url, url, False))
    for url in cfg["stb_official_pages"]:
        sources.append(("official:" + url, url, True))
    if cfg.get("primary_sources_file"):
        registry = load_json(BASE / cfg["primary_sources_file"], None)
        if not isinstance(registry, dict) or not registry.get("sources"):
            raise ValueError("Primary source registry is missing or empty")
        for spec in registry["sources"]:
            if spec.get("enabled", True):
                sources.append(("primary:" + spec["id"], spec["url"], spec))
    for spec in cfg.get("discovery_sources", []):
        if spec.get("enabled", True):
            sources.append(("discovery:" + spec["id"], spec["url"], spec))
    sources = [s for s in sources if not excluded_entry({"source": s[1],
                 "feed_url": s[2].get("request_url") if isinstance(s[2], dict) else None,
                 "primary_source_id": s[0],
                 "discovery_name": s[2].get("company") if isinstance(s[2], dict) else None})]
    if len({s[0] for s in sources}) != len(sources):
        raise ValueError("Source IDs must be unique")
    def priority(source):
        sid, _, spec = source
        if sid.startswith("sec:issuer:"):
            return 0
        if isinstance(spec, dict):
            if spec.get("discovery_category"):
                return 4
            return 0 if spec["role"] == "service" else 1
        if sid.startswith(("docket:", "official:")):
            return 2
        return 4 if any(host in sid for host in ("reddit.com", "truckingboards.com")) else 3
    return sorted(sources, key=priority)


def collect_source(source):
    source_id, url, is_html = source
    try:
        if source_id.startswith("sec:issuer:"):
            entries = sec_filings.parse(fetch(url, sec=True), is_html, url)
        elif source_id == "official:fr-public-inspection":
            entries = fr.parse(fetch(url, timeout=15, attempts=2), fetch, normal, inspection=True)
        elif source_id == "official:fr-daily-issue" or source_id.startswith("official:fr-delayed-issue:"):
            day = fr.day_now() if source_id == "official:fr-daily-issue" else source_id.rsplit(":",1)[-1]
            entries = fr.parse(fetch(fr.issue_url(day), timeout=15, attempts=2), fetch, normal, day=day)
            if source_id.startswith("official:fr-delayed-issue:"):
                for item in entries: item["fr_delayed_checked_day"] = fr.day_now()
        elif source_id == "official:fmc-public-inspection":
            entries = fmc_inspection_items(fetch(url, timeout=15, attempts=2), url)
        elif source_id == doj.SOURCE_ID:
            entries = doj.collect(fetch)
        elif source_id.startswith(policy.PREFIX):
            previous = load_json(STATE_FILE,{}).get("sources",{}).get(source_id,{}).get("policy_tracked_bills",[])
            entries = policy.collect(source_id, url, fetch, previous)
        elif source_id.startswith(court.PREFIX):
            entries = court.collect(source_id, url, fetch, load_json(WATCHLIST_FILE, None))
        elif source_id == ff.SOURCE_ID:
            entries = ff_review.collect(fetch, cached=load_json(STATE_FILE, {}).get("sources",{}).get(ff.SOURCE_ID,{}).get("freightfiles_reviews",{}))
        elif source_id == usdot.SOURCE_ID:
            entries = usdot.collect(fetch)
        elif url == FMC_RSS_URL:
            entries = fmc_rss_items(fetch(url, timeout=15, attempts=2), url)
        elif isinstance(is_html, dict):
            spec = is_html
            body = json.dumps(spec["post_json"]).encode() if spec.get("post_json") is not None else None
            request_headers = {"Content-Type": "application/json"} if body else None
            if source_id in {"discovery:aar-press-releases", "discovery:aar-weekly-traffic"}:
                # Use an identified RSS client and request the official XML directly.
                request_headers = {"User-Agent": USER_AGENT,
                                   "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.1"}
            raw = fetch(spec.get("request_url", url),
                        timeout=spec.get("timeout", 20),
                        attempts=spec.get("attempts", 2),
                        data=body, request_headers=request_headers)
            parsers = {"rss": lambda raw, spec: rss_items(raw, spec["url"]), "html": primary_html_items,
                       "inline": inline_items, "documents": document_items, "central": central_items, "notices": notice_items, "lazaro": lazaro_items}
            items = parsers[spec["kind"]](raw, spec)
            if spec.get("discovery_category"):
                entries = items
                for item in entries:
                    item.update(discovery_category=spec["discovery_category"], discovery_name=spec["company"],
                                community=spec["discovery_category"] == "community")
            else:
                entries = decorate_primary(items, spec)
                if spec.get("observe_releases"):
                    hosts = {urllib.parse.urlsplit(url).netloc.lower().removeprefix("www.")}
                    # The publisher’s featured latest item may only date its detail page.
                    for item in [item for item in entries if not item.get("published")][:1]:
                        resolve_publication_time(item, fetch, hosts, allow_date_only=True)
        elif is_html:
            entries = load_official_stb(url)
        elif "businesswire.com/newsroom/" in url:
            entries = businesswire_items(fetch(url), url)
        else:
            entries = rss_items(fetch(url, sec=source_id.startswith("sec:")), url)
        return [item for item in entries if not excluded_entry(item)], None
    except Exception as exc:
        return None, exc


def collect_completed(source_specs):
    """Yield the fastest finished source first, independent of slow social feeds."""
    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = {pool.submit(collect_source, spec): spec for spec in source_specs}
        for future in as_completed(futures):
            entries, error = future.result()
            yield futures[future], (entries, error)


def prepare_record(record):
    """Resolve a candidate destination before any alert, journal or export write."""
    entry = record.get("entry") or {}
    if excluded_entry(entry):
        record.update(status="excluded", entry=None)
        return False
    if not public_url(entry.get("link")):
        record.update(status="invalid_link", entry=None)
        return False
    if entry.get("court_filing_kind"):
        if not court_filings.safe_link(entry):
            record.update(status="invalid_link", entry=None)
            return False
        # The public feed itself supplies this docket link. Do not visit paid
        # PACER document or docket-report URLs or redirect to a login page.
        entry["resolved_url"] = entry["link"]
        return True
    try:
        agent = BROWSER_USER_AGENT
        if sec_filings.sec_host(entry["link"]):
            agent = os.environ.get("SEC_USER_AGENT", "").strip()
            if not agent:
                return False
        entry["resolved_url"] = final_destination(entry["link"], agent)
    except ExcludedSource:
        record.update(status="excluded", entry=None)
        return False
    except (OSError, RuntimeError, ValueError) as exc:
        LOG.info("Candidate destination not verified (%s)", type(exc).__name__)
        return False
    if excluded_entry(entry):
        record.update(status="excluded", entry=None)
        return False
    return True


def deliver_record(record):
    entry, label = record["entry"], record["label"]
    if excluded_entry(entry):
        record.update(status="excluded", entry=None)
        return False
    entry = {**entry, "link": entry.get("resolved_url") or entry.get("link", "")}
    message = f"{entry['title']}\nPublished: {entry.get('published') or 'Not provided'}\nSource: {label[2]}\nOriginal: {entry.get('link', '')}"
    if entry.get("summary"):
        message += "\nSource excerpt: " + entry["summary"][:500]
    if entry.get("ff_review_status") in {"read","partial"}:
        message += "\nPrimary document review: " + entry["ff_review_status"] + " (extractive; not a full legal analysis)"
        message += "\nPreliminary shipper relevance: " + entry.get("ff_impact","UNCLEAR") + "\n" + entry.get("ff_shipper_action","")
    publish(f"{label[0]} | {label[1]}", message, entry.get("link", ""),
            priority=4 if label[0] == "P1" else 3)
    log_delivery(entry, label)
    record["status"] = "sent"
    record["entry"] = None
    return True


def alert_freshness(item, max_age, at=None):
    special = fr.issue_freshness(item, at)
    if special is not None:
        return special
    special = doj.first_observation_freshness(item, max_age, at)
    if special is not None:
        return special
    special = policy.freshness(item, max_age, at)
    if special is not None:
        return special
    special = court.freshness(item, max_age, at)
    if special is not None:
        return special
    special = ff.freshness(item,max_age,at)
    if special is not None:
        return special
    special = usdot.freshness(item,max_age,at)
    if special is not None:
        return special
    if at is None:
        return freshness_verdict(item, max_age)
    return freshness_verdict(item, max_age, at)


def federal_register_alerted(seen, max_age):
    """Only previously delivered or still-fresh queued official documents suppress a catch-up."""
    numbers = set()
    for record in seen.values():
        entry = record.get("entry") or {}
        number = record.get("fr_document_number") or fr.document_number(entry)
        if number and (record.get("status") == "sent" or
                (record.get("status") == "pending" and alert_freshness(entry, max_age) == "fresh")):
            numbers.add(number)
    # Older durable records omitted document numbers after delivery. Recover from
    # the actual journal, not from mere observations or unrelated similar titles.
    if LOG_FILE.exists():
        with LOG_FILE.open(encoding="utf-8") as journal:
            for line in journal:
                try:
                    number = fr.document_number(json.loads(line))
                except (ValueError, TypeError):
                    continue
                if number:
                    numbers.add(number)
    return numbers


def run(cfg, dry_run=False):
    started = time.monotonic()
    state = load_json(STATE_FILE, {"version": 2, "seen": {}, "sources": {}})
    if state.get("version") != 2:
        raise ValueError("Unsupported seen_items.json version; do not silently discard history")
    seen, sources = state["seen"], state["sources"]
    title_cutoff = datetime.now(UTC) - timedelta(days=7)
    issuer_titles = {
        k: v for k, v in state.get("issuer_title_seen", {}).items()
        if (publication_timestamp(v) or datetime.min.replace(tzinfo=UTC)) >= title_cutoff
    }
    source_count = 0
    new_count = 0
    errors = []
    queue = []
    total = 0
    unresolved_destinations = 0
    freshness_holds = {}
    timestamp_lookups = 0
    max_age = cfg.get("max_alert_age_minutes", 120)
    fr_alerted = federal_register_alerted(seen, max_age)
    # Exact primary-document aliases from previously delivered or still-fresh
    # FreightFiles items only; quiet baselines must never suppress primary news.
    ff_reported={r["ff_primary_key"] for r in seen.values() if r.get("ff_primary_key") and (r.get("status")=="sent" or (r.get("status")=="pending" and alert_freshness(r.get("entry") or {},max_age)=="fresh"))}
    source_specs = expanded_sources(cfg)
    # Recheck the preceding business day's edition only if it was unavailable.
    if cfg.get("federal_register_reconciliation"):
        previous = fr.previous_weekday()
        if previous in state.get("fr_pending_issue_dates", []):
            source_specs.append(("official:fr-delayed-issue:" + previous, fr.ISSUE, False))
    edgar_configured = bool(os.environ.get("SEC_USER_AGENT", "").strip())
    edgar_ids = {sid for sid, _, _ in source_specs if sid.startswith("sec:")}
    if edgar_ids and not edgar_configured:
        LOG.warning("EDGAR coverage gap: SEC_USER_AGENT not configured; %s SEC checks skipped", len(edgar_ids))
    quarantine_registry = load_json(BASE / "source_quarantine.json", {}).get("sources", {})
    for sid, url, spec in source_specs:
        h = sources.setdefault(sid, {"seeded": False, "failures": 0})
        quarantine.initialize(h, quarantine_registry.get(sid), url, time.time())
        if isinstance(spec, dict):
            h.update({"company": spec["company"], "role": spec["role"], "url": url,
                      "kind": spec["kind"], "country": spec.get("country"), "modes": spec.get("modes", [])})
    for sid in edgar_ids:
        if edgar_configured:
            sources[sid].pop("coverage_skip", None)
        else:
            sources[sid]["coverage_skip"] = "SEC_USER_AGENT not configured"
    due_specs = [s for s in source_specs
                 if (edgar_configured or s[0] not in edgar_ids)
                 and quarantine.due(sources[s[0]], time.time())]
    edgar_checked = {sid for sid, _, _ in due_specs if sid in edgar_ids}
    edgar_succeeded = set()
    delivered = 0
    push_failed = False
    for (source_id, url, is_html), (entries, error) in collect_completed(due_specs):
        health = sources.setdefault(source_id, {"seeded": False, "failures": 0})
        try:
            if error:
                raise error
            previous_success = health.get("last_success")
            # DOJ publishes calendar dates. Its two-probe recovery requires a valid
            # official dated release in a schema-validated complete API window.
            probe = doj.date_probe if source_id == doj.SOURCE_ID else (court.date_probe if source_id.startswith(court.PREFIX) else (ff.probe if source_id==ff.SOURCE_ID else (usdot.probe if source_id==usdot.SOURCE_ID else publication_timestamp)))
            if not quarantine.recovered(health, entries, probe, time.time()):
                health["last_recovery_probe"] = now()
                continue
            source_count += 1
            health.pop("excluded_by_policy", None)
            health.update({"last_success": now(), "last_count": len(entries), "failures": 0, "error": "", "next_check_epoch": 0})
            if source_id == "official:fr-daily-issue" or source_id.startswith("official:fr-delayed-issue:"):
                issue_date = fr.day_now() if source_id == "official:fr-daily-issue" else source_id.rsplit(":",1)[-1]
                health["issue_date"] = issue_date
                gaps = sum(x.get("fr_body_status") in {"unavailable","limit"} for x in entries)
                health["issue_status"] = ("published_with_body_gaps" if gaps else "published") if entries else "not_yet_available"
                health["material_candidates"] = sum(bool(x.get("fr_material")) for x in entries)
                pending = set(state.get("fr_pending_issue_dates", []))
                if entries and not gaps:
                    pending.discard(issue_date)
                else:
                    pending.add(issue_date)
                state["fr_pending_issue_dates"] = sorted(pending)[-7:]
            if source_id.startswith("official:fr-"):
                health["targeted_body_gaps"] = sum(x.get("fr_body_status") in {"unavailable","limit"} for x in entries)
            if source_id == doj.SOURCE_ID:
                health["doj_material_candidates"] = sum(bool(x.get("doj_material")) for x in entries)
                health["doj_time_precision"] = "calendar date; bounded first observation for alerts"
            if source_id.startswith(policy.PREFIX):
                health["policy_records"]=[{k:v for k,v in x.items() if k.startswith("policy_") or k in {"title","link","published","summary","primary_item_id"}} for x in entries if x.get("policy_kind") not in {"bill_package","law_package"}]
                health["policy_material_candidates"]=sum(bool(x.get("policy_material")) for x in entries)
                if source_id == policy.PREFIX+"federal-bills":
                    health["policy_tracked_bills"]=sorted({x["policy_entity"] for x in entries if x.get("policy_kind")=="bill_status"})
            if source_id.startswith(court.PREFIX):
                health["court_material_candidates"] = sum(bool(x.get("court_material")) for x in entries)
                health["court_time_precision"] = "filing or posted date; explicitly labeled GovInfo package timestamp"
                if source_id == texas_case.SOURCE_ID:
                    health["court_time_precision"] = "Texas exact docket event date; newly observed, posting time unknown"
                if source_id.startswith(court_filings.PREFIX):
                    health["court_time_precision"] = "official docket-event clock" if not source_id.startswith(court_filings.PREFIX+"recap-") else "RECAP document date only; 20-result search cap"
                    health["court_search_cap_reached"] = source_id.startswith(court_filings.PREFIX+"recap-") and len(entries)>=20
            ff_initial_review = source_id == ff.SOURCE_ID and "freightfiles_reviews" not in health
            if source_id==ff.SOURCE_ID:
                health["freightfiles_material_candidates"]=sum(bool(x.get("ff_material")) for x in entries)
                health["freightfiles_time_precision"]="calendar date; bounded first observation"
                reviews={x["link"]: {k:v for k,v in x.items() if k.startswith("ff_") or k in {"title","link","source","summary","published","publication_time_basis"}} for x in entries if x.get("ff_review_status")}
                health["freightfiles_reviews"]=reviews
                health["freightfiles_review_counts"]={status:sum(x.get("ff_review_status")==status for x in reviews.values()) for status in ("read","partial","unavailable","no_public_primary","deferred")}
            if source_id == usdot.SOURCE_ID:
                health["usdot_material_candidates"] = sum(bool(x.get("usdot_material")) for x in entries)
                health["usdot_time_precision"] = "calendar date; bounded first observation"
            if source_id in edgar_ids:
                edgar_succeeded.add(source_id)
            if isinstance(is_html, dict):
                health.update({"company": is_html["company"], "role": is_html["role"], "url": url, "kind": is_html["kind"],
                               "country": is_html.get("country"), "modes": is_html.get("modes", [])})
                if is_html.get("observe_releases"):
                    # Preserve the public observations, independently of alert eligibility.
                    # A date-only release is not considered fresh by the push gate.
                    observed = {item["link"]: item for item in health.get("observed_releases", [])}
                    for item in entries:
                        if not excluded_entry(item):
                            previous = observed.get(item["link"], {})
                            observed[item["link"]] = {
                                "title": item["title"], "link": item["link"],
                                "published": item.get("published") or previous.get("published") or None,
                                "last_observed_at": health["last_success"],
                            }
                    health["observed_releases"] = sorted(
                        observed.values(), key=lambda item: (item["last_observed_at"], item["published"] or ""),
                        reverse=True,
                    )[:20]
            for item in entries:
                if excluded_entry(item):
                    continue
                if source_id == doj.SOURCE_ID:
                    if not item.get("doj_material"):
                        continue
                    item["doj_observed_after"] = previous_success
                    item["doj_observed_at"] = health["last_success"]
                if source_id.startswith(policy.PREFIX):
                    if not item.get("policy_material"):continue
                    item["policy_observed_after"]=previous_success
                    item["policy_observed_at"]=health["last_success"]
                    if item.get("policy_fr_number") and item["policy_fr_number"] in fr_alerted:continue
                if source_id.startswith(court.PREFIX):
                    if not item.get("court_material"):
                        continue
                    item["court_observed_after"] = previous_success
                    item["court_observed_at"] = health["last_success"]
                if source_id == usdot.SOURCE_ID:
                    if not item.get("usdot_material"):
                        continue
                    item["usdot_observed_after"] = previous_success
                    item["usdot_observed_at"] = health["last_success"]
                ffkey=None
                if source_id==ff.SOURCE_ID:
                    if not item.get("ff_material"):continue
                    item["ff_observed_after"]=previous_success
                    item["ff_observed_at"]=health["last_success"]
                    if item.get("ff_primary_identity"):
                        ffkey=item_key({"primary_item_id":item["ff_primary_identity"]})
                        old_primary=seen.get(ffkey,{})
                        if ffkey in ff_reported or old_primary.get("status")=="sent" or (old_primary.get("status")=="pending" and alert_freshness(old_primary.get("entry") or {},max_age)=="fresh"):continue
                key = item_key(item)
                if key in ff_reported:continue
                number = fr.document_number(item) or item.get("ff_fr_number")
                if number in fr_alerted:
                    continue
                title_key = issuer_title_key(item)
                old = seen.get(key)
                if old and not (item.get("fr_body_status") == "read" and old.get("fr_body_status") in {"unavailable","limit"} and old.get("status") in {"ignored","baseline"}):
                    # Seed the opt-in alias from prior real alerts, without
                    # changing the existing canonical item key or baselines.
                    if title_key and old.get("status") in {"sent", "pending"}:
                        first = publication_timestamp(old.get("first_seen"))
                        if first and first >= title_cutoff:
                            issuer_titles.setdefault(title_key, old["first_seen"])
                    continue
                if title_key in issuer_titles:
                    continue
                total += 1
                label = label_item(item, cfg)
                hold_reason = None
                # A newly enabled daily catch-up may report material items from today, not old issues.
                deliver_eligible = health["seeded"] or item.get("fr_pass") == "published_issue"
                if ff_initial_review and item.get("ff_review_status"):
                    deliver_eligible = False
                if deliver_eligible and label:
                    reason = alert_freshness(item, max_age)
                    if reason == "unverified_publication_time" and (item.get("primary_company") or (item.get("discovery_category") and item["discovery_category"] != "community")) and timestamp_lookups < 10:
                        timestamp_lookups += 1
                        hosts = {urllib.parse.urlsplit(url).netloc.lower().removeprefix("www.")}
                        if isinstance(is_html, dict):
                            hosts.update(is_html.get("allowed_hosts", []))
                        if item.get("publication_schema"):
                            resolve_publication_time(item, fetch, hosts, schema=item["publication_schema"])
                        else:
                            resolve_publication_time(item, fetch, hosts)
                        reason = alert_freshness(item, max_age)
                    if reason != "fresh":
                        hold_reason = reason
                        freshness_holds[reason] = freshness_holds.get(reason, 0) + 1
                        label = None
                record = {"first_seen": now(), "title": item["title"][:180],
                          "status": "pending" if label else "ignored", "entry": item if label else None,
                          "label": label}
                if item.get("policy_kind"):
                    record["policy_entity"]=item.get("policy_entity")
                if item.get("court_case_watch"):
                    record["court_case_watch"] = item["court_case_watch"]
                if number:
                    record["fr_document_number"] = number
                if ffkey:
                    record["ff_primary_key"]=ffkey
                if item.get("fr_body_status"):
                    record["fr_body_status"] = item["fr_body_status"]
                if hold_reason:
                    record["freshness_hold"] = hold_reason
                seen[key] = record
                if deliver_eligible and label:
                    if ffkey:ff_reported.add(ffkey)
                    if number:
                        fr_alerted.add(number)
                    if title_key:
                        issuer_titles[title_key] = record["first_seen"]
                    queue.append((key, record))
                    new_count += 1
                    # Notify on a direct company update as soon as it is parsed.
                    send_now = delivered < (MAX_ALERTS_PER_RUN if label[0] == "P1" else MAX_ALERTS_PER_RUN // 2)
                    if item.get("primary_company") and not dry_run and not push_failed and send_now and prepare_record(record):
                        try:
                            remember_research_item(state, item, label, record["first_seen"])
                            if deliver_record(record):
                                delivered += 1
                            atomic_save(STATE_FILE, state)
                        except RuntimeError as exc:
                            errors.append(("ntfy", str(exc)))
                            push_failed = True
                else:
                    # On a source's first successful read, seed existing entries quietly.
                    record["status"] = "baseline" if not health["seeded"] else "ignored"
                    record["entry"] = None
                    record["label"] = None
            if not health["seeded"]:
                health["seeded"] = True
                LOG.info("Baseline seeded for %s (%s entries)", source_id, len(entries))
        except ExcludedSource:
            health["excluded_by_policy"] = True
            health["last_policy_check"] = now()
            LOG.info("Source excluded by publisher policy: %s", source_id)
        except Exception as exc:
            if source_id == "official:fr-daily-issue" and health.get("issue_date") != fr.day_now():
                state["fr_pending_issue_dates"] = sorted(set(state.get("fr_pending_issue_dates", [])) | {fr.day_now()})[-7:]
            health["failures"] = health.get("failures", 0) + 1
            health["error"] = str(exc)[:260]
            health["last_error"] = now()
            quarantine.failure(health, exc, time.time())
            errors.append((source_id, str(exc)))
            LOG.warning("Source failed: %s: %s", source_id, exc)
    # Recover notification attempts from previous runs. Failures stay pending.
    queued_keys = {key for key, _ in queue}
    for key, record in seen.items():
        if record.get("status") == "pending" and key not in queued_keys:
            queue.append((key, record))
    # A previously queued alert must still be fresh at delivery time.
    for _, record in queue:
        if record.get("status") == "pending":
            if excluded_entry(record.get("entry") or {}):
                record.update(status="excluded", entry=None)
                continue
            if is_global_maritime_report(record["entry"]) and not has_global_maritime_nexus(record["entry"]):
                record.update(status="ignored", entry=None, label=None)
                continue
            reason = alert_freshness(record["entry"], max_age)
            if reason != "fresh":
                record.update(status="expired", entry=None, freshness_hold=reason)
                freshness_holds[reason] = freshness_holds.get(reason, 0) + 1
    queue = [(key, record) for key, record in queue if record.get("status") == "pending"]
    # Validate remaining candidates concurrently; unscreened candidates stay pending.
    checkable = sorted(queue, key=lambda p: (0 if p[1]["label"][0] == "P1" else 1, p[1]["first_seen"]))
    if not dry_run:
        with ThreadPoolExecutor(max_workers=8) as pool:
            prepared = list(pool.map(prepare_record, [p[1] for p in checkable[:64]]))
        unresolved_destinations = sum(p[1]["status"] == "pending" and not ready
                                      for p, ready in zip(checkable, prepared)) + max(0, len(checkable) - 64)
        queue = [p for p, ready in zip(checkable, prepared) if ready]
        for _, record in queue:
            remember_research_item(state, record["entry"], record["label"], record["first_seen"])
    queue.sort(key=lambda p: (0 if p[1]["label"][0] == "P1" else 1, p[1]["first_seen"]))
    # Batch routine docket filings to avoid turning heavy filing days into 100+ pushes.
    docket = [(k, r) for k, r in queue if r["label"][0] == "P2" and r["label"][1] == "STB FD 36873"]
    others = [(k, r) for k, r in queue if (k, r) not in docket]
    if docket:
        batch = docket[:30]
        summary = "\n".join("• " + r["entry"]["title"][:110] for _, r in batch[:6])
        if len(batch) > 6:
            summary += f"\n...plus {len(batch)-6} more filings."
        msg = f"{len(batch)} new records in FD 36873 (filings/comments):\n{summary}\n\nReview each source link in alerts.jsonl. Verify against STB."
        link = cfg["stb_docket_feed"]
        if dry_run:
            LOG.info("[DRY RUN] docket batch: %s", msg)
        else:
            try:
                publish("STB FD 36873: new records", msg, link, priority=3)
                for key, r in batch:
                    entry = r["entry"]
                    log_delivery({**entry, "link": entry.get("resolved_url", entry.get("link"))}, r["label"])
                    r["status"] = "sent"
                    r["entry"] = None
                delivered += 1
            except RuntimeError as exc:
                errors.append(("ntfy", str(exc)))
                push_failed = True
                LOG.error("STB notification failure (will retry): %s", exc)
    for key, record in others[:max(0, MAX_ALERTS_PER_RUN - delivered)]:
        entry, label = record["entry"], record["label"]
        title = f"{label[0]} | {label[1]}"
        message = f"{entry['title']}\nPublished: {entry.get('published') or 'Not provided'}\nSource: {label[2]}\nOriginal: {entry.get('link', '')}"
        if dry_run:
            LOG.info("[DRY RUN] %s: %s", title, message)
            continue
        try:
            if deliver_record(record):
                delivered += 1
        except RuntimeError as exc:
            errors.append(("ntfy", str(exc)))
            LOG.error("Alert failed (will retry): %s", exc)
            push_failed = True
            break  # don't overwhelm a failing notification endpoint

    # Source failures are consolidated in the quiet daily operations report.
    active_sources = {sid: sources[sid] for sid, _, _ in source_specs}

    if len(seen) > MAX_SEEN:
        # Preserve every undelivered alert; prune only old processed records.
        eligible = sorted((k for k, r in seen.items() if r.get("status") != "pending" and not r.get("court_case_watch")),
                          key=lambda k: seen[k]["first_seen"])
        for k in eligible[:max(0, len(seen) - MAX_SEEN)]:
            del seen[k]
    state["last_run_utc"] = now()
    if issuer_titles or "issuer_title_seen" in state:
        state["issuer_title_seen"] = issuer_titles
    covered_names = set()
    for sid, _, spec in source_specs:
        h = sources[sid]
        if isinstance(spec, dict) and not spec.get("discovery_category") and h.get("seeded") and h.get("failures", 0) == 0 and not h.get("quarantined"):
            covered_names.update(spec.get("aliases", [spec["company"]]))
    regional = {}
    for sid, _, spec in source_specs:
        if not isinstance(spec, dict) or not (spec.get("country") or spec.get("countries")):
            continue
        operational = sources[sid].get("seeded") and sources[sid].get("failures", 0) == 0 and not sources[sid].get("quarantined")
        for country_code in spec.get("countries", [spec.get("country")]):
            country = regional.setdefault(country_code, {})
            for mode in spec.get("modes", []):
                bucket = country.setdefault(mode, {"registered": set(), "operational": set()})
                bucket["registered"].add(spec["company"])
                if operational:
                    bucket["operational"].add(spec["company"])
    regional = {country: {mode: {"registered_entities": sorted(b["registered"]),
                                "operational_entities": sorted(b["operational"]),
                                "entities_without_working_reader": sorted(b["registered"] - b["operational"])}
                         for mode, b in modes.items()} for country, modes in regional.items()}
    port_health = port_operations.run(state, fetch, publish, log_delivery, dry_run=dry_run) if cfg.get("port_operations_enabled", False) else {}
    ep724_health = ep724_monitor.run(state, fetch, publish, log_delivery, dry_run=dry_run) if cfg.get("ep724_enabled", False) else {}
    edgar_coverage = {"configured": edgar_configured, "registered": len(edgar_ids),
                      "checked": len(edgar_checked), "successful": len(edgar_succeeded),
                      "skipped_missing_contact": 0 if edgar_configured else len(edgar_ids),
                      "sources_not_verified_this_run": sorted(edgar_ids - edgar_succeeded)}
    health_doc = {"last_run_utc": now(), "regional_coverage": regional,
                  "policy_activation": {"regulations_gov": ("configured" if os.environ.get("REGULATIONS_GOV_API_KEY","").strip() and os.environ.get("REGULATIONS_GOV_API_KEY","").strip()!="DEMO_KEY" else "registered key required") if cfg.get("regulations_gov_watch") else "disabled"},
                  "edgar_coverage": edgar_coverage,
                  "ep724": ep724_health,
                  "port_operations": port_health,
                  "freshness_holds": freshness_holds, "unresolved_destinations": unresolved_destinations, "max_alert_age_minutes": max_age, "successful_sources": source_count,
                  "source_count": len(active_sources), "queued_alerts": sum(r.get("status") == "pending" for r in seen.values()),
                  "notification_batches_sent": delivered, "source_errors": len(errors), "sources": active_sources,
                  "quarantined_sources": sum(bool(h.get("quarantined")) for h in active_sources.values()),
                  "manual_repair_sources": sum(h.get("retry_policy") == "manual" for h in active_sources.values()),
                  "checked_sources": len(due_specs), "backoff_sources": len(source_specs) - len(due_specs) - edgar_coverage["skipped_missing_contact"],
                  "elapsed_seconds": round(time.monotonic() - started, 2),
                  "primary_sources": sum(s[0].startswith("primary:") for s in source_specs),
                  "primary_sources_successful": sum(sid.startswith("primary:") and h.get("failures") == 0 and h.get("seeded") and not h.get("quarantined") for sid, h in active_sources.items()),
                  "direct_company_names_covered": len(covered_names),
                  "company_names_without_live_primary": sorted(set(cfg["companies"]) - covered_names) if cfg.get("primary_sources_file") else []}
    if not dry_run:
        if "research_items" in state:
            state["research_items"] = {item["id"]: item for item in research_items(state, datetime.now(UTC))}
        atomic_save(STATE_FILE, state)
        atomic_save(HEALTH_FILE, health_doc)
    LOG.info("Completed: %s sources OK; %s new qualifying items; %s pushes; %s pending; %s errors",
             source_count, new_count, delivered, health_doc["queued_alerts"], len(errors))
    # Fail visibly if *all* sources failed. Partial failures are recorded in health.json.
    return 1 if source_count == 0 or push_failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-push", action="store_true", help="Publish a real delivery test to your phone")
    parser.add_argument("--check-config", action="store_true", help="Validate config, no network")
    parser.add_argument("--dry-run", action="store_true", help="Read sources but send/save nothing")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_json(WATCHLIST_FILE, None)
    if not isinstance(cfg, dict) or not cfg.get("companies") or not cfg.get("rss_feeds"):
        parser.error("watchlist.json is missing or incomplete")
    if args.check_config:
        print(json.dumps({"company_alias_entries": len(cfg["companies"]),
                          "rss_feeds": len(cfg["rss_feeds"]),
                          "html_feeds": len(cfg.get("html_feeds", [])),
                          "primary_sources": sum(s[0].startswith("primary:") for s in expanded_sources(cfg)),
                          "stb_pages": len(cfg["stb_official_pages"]),
                          "docket_feed": cfg["stb_docket_feed"]}, indent=2))
        return 0
    if args.test_push:
        publish("Freight Tripwire test", "Freight Tripwire delivery test accepted by ntfy. This is a test, not a news alert. Check your phone to confirm device delivery.",
                "https://github.com/" + os.environ.get("GITHUB_REPOSITORY", "metshr31/freight-tripwire") + "/actions", priority=3)
        print("ntfy accepted the test push. Confirm it appeared on the phone.")
        return 0
    return run(cfg, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())