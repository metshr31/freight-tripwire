"""Exact public Texas Supreme Court docket watch; not a statewide case census."""
from datetime import datetime, date, timezone
import hashlib
import json
import re
from urllib.parse import urljoin, urlsplit, parse_qs, urlencode, urlunsplit
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup

CASE = "26-0803"
CAPTION = "Highway App, Inc. v. KenDann Transport"
URL = "https://search.txcourts.gov/Case.aspx?cn=26-0803&coa=cossup"
SOURCE_ID = "official:court:texas-26-0803"
START = date(2026, 12, 31)
LOCAL = ZoneInfo("America/Chicago")
GUID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I)
ADMIN = {"case forwarded to court", "clerk's record", "court reporter/recorder's record"}

def source():
    return (SOURCE_ID, URL, False)

def norm(s):
    return " ".join(s.split())

def media(href):
    u = urlsplit(urljoin(URL, href))
    q = parse_qs(u.query, keep_blank_values=True)
    if (u.scheme != "https" or u.netloc != "search.txcourts.gov" or
        u.path.casefold() != "/searchmedia.aspx" or u.fragment or
        set(q) != {"MediaVersionID", "coa", "DT", "MediaID"} or
        any(len(v) != 1 for v in q.values()) or q["coa"] != ["cossup"] or
        not GUID.fullmatch(q["MediaID"][0]) or not GUID.fullmatch(q["MediaVersionID"][0])):
        raise ValueError("Unexpected Texas case document link")
    return q["MediaID"][0].lower(), q["MediaVersionID"][0].lower(), urlunsplit((u.scheme, u.netloc, u.path, urlencode([(k, v[0]) for k, v in q.items()]), ""))

def parse(raw):
    soup = BeautifulSoup(raw, "html.parser")
    panel = soup.select_one("#panelTextSelection")
    if not panel:
        raise ValueError("Texas case identity panel missing")
    fields = {}
    for label in panel.select("label.form1"):
        row = label.find_parent("div", class_="row-fluid")
        body = row.select_one(".span10") if row else None
        if body:
            fields[norm(label.get_text(" ", strip=True))] = norm(body.get_text(" ", strip=True))
    if (fields.get("Case:") != CASE or fields.get("Style:", "").casefold() != "highway app, inc."
        or fields.get("v.:", "").casefold() != "kendann transport"):
        raise ValueError("Texas case caption/number mismatch")
    entries = {}
    known_media = set()
    for suffix in ("grdEvents", "grdBriefs"):
        table = soup.select_one("table[id$='" + suffix + "']")
        if not table:
            raise ValueError("Texas case event/brief table missing")
        rows = table.find_all("tr", recursive=False)
        if not rows or not rows[0].find("th"):
            raise ValueError("Texas docket table headers missing")
        for row in rows[1:]:
            cells = row.find_all("td", recursive=False)
            if len(cells) != 5:
                raise ValueError("Texas docket incomplete or paginated table")
            day = datetime.strptime(norm(cells[0].get_text(" ", strip=True)), "%m/%d/%Y").date()
            kind, disposition, remarks = (norm(c.get_text(" ", strip=True)) for c in cells[1:4])
            if not kind:
                raise ValueError("Texas case event type missing")
            documents = [media(a["href"]) for a in cells[4].select("a[href]")]
            if suffix == "grdBriefs" and documents and all(x[:2] in known_media for x in documents):
                continue
            known_media.update(x[:2] for x in documents)
            # Count one event, not one notice and one brief. Include the versions
            # so a genuinely amended document is distinct; presentation order is not identity.
            identity = json.dumps([CASE, day.isoformat(), kind.casefold(), disposition.casefold(),
                                   remarks, sorted(x[:2] for x in documents)], ensure_ascii=False)
            digest = hashlib.sha256(identity.encode()).hexdigest()
            entries[digest] = {
                "title": f"Texas Supreme Court {CASE}: {CAPTION} — {kind}",
                "summary": ("Docket event dated " + day.isoformat() + ". " +
                            (disposition + ". " if disposition else "") + remarks)[:900],
                "link": documents[0][2] if documents else URL,
                "source": URL, "published": day.isoformat(),
                "court_file_date": day.isoformat(), "court_time_kind": "texas_case",
                "court_company": "Highway App",
                "court_material": kind.casefold() not in ADMIN,
                "court_case_watch": CASE,
                "primary_item_id": "court:texas:" + CASE + ":" + digest,
                "publication_time_basis": "Texas docket event date; exact public posting time unknown",
            }
    if not entries:
        raise ValueError("Texas docket unexpectedly empty")
    return list(entries.values())

def collect(fetch):
    return parse(fetch(URL, timeout=15, attempts=1))

def freshness(item, max_age, at=None):
    # Explicit watched-docket exception: a new event after a successful seed is
    # a newly observed update, not a claim it was posted in the last 120 minutes.
    # This allows catching overnight/weekend/holiday postings. Existing exact
    # event identities remain preserved by watcher.py; historical seed is quiet.
    at = at or datetime.now(timezone.utc)
    try:
        previous = datetime.fromisoformat(item["court_observed_after"])
        observed = datetime.fromisoformat(item["court_observed_at"])
        filed = date.fromisoformat(item["court_file_date"])
        if not previous.tzinfo or not observed.tzinfo or not at.tzinfo:
            return "unverified_publication_time"
    except (KeyError, TypeError, ValueError):
        return "unverified_publication_time"
    if filed < START or filed > observed.astimezone(LOCAL).date():
        return "stale"
    if not previous <= observed <= at or (at - observed).total_seconds() > max_age * 60:
        return "unverified_publication_time"
    return "fresh"
