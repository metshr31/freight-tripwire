"""Nationwide DOJ press releases, limited to commercially relevant freight cases.

The DOJ API date is a calendar date encoded as noon UTC, not a posting time.
A bounded first-observation interval can establish a newly observed release,
but not a precise publication time. Never use the API's creation time as one.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlencode, urlsplit, urlunsplit
import json
import re
import time
from bs4 import BeautifulSoup

API = "https://www.justice.gov/api/v1/press_releases.json"
SOURCE_ID = "official:doj-freight"
ET = ZoneInfo("America/New_York")
UTC = timezone.utc
PAGE_SIZE = 50
MAX_PAGES = 8
SECTOR = re.compile(r"\b(?:trucking (?:company|companies|business|firm|carrier|industry|operator|owner)|motor carriers?|freight (?:broker|brokerage|carrier|forwarder|company|transportation|shipping|fraud|theft|invoice|services?)s?|cargo (?:theft|fraud|shipments?|carrier|shipping|terminal)|(?:interstate|commercial|freight) shipments?|shipment theft|shipping (?:company|companies|invoice|fraud|services?|containers?|carrier)|bills? of lading|commercial freight|intermodal (?:rail|freight|transportation|shipments?)|railroad(?:s| company| carrier)?|freight trains?|ocean (?:carrier|shipping)|container shipping|trucking (?:invoice|freight)|logistics (?:company|companies|provider|firm|business)|drayage|warehouse(?:s| operator) (?:theft|fraud)|air cargo)\b",re.I)
EVENT = re.compile(r"\b(?:fraud(?:ulent)?|theft|steal(?:ing|s)?|stolen (?:cargo|shipments?)|embezzl\w*|antitrust|price.fix\w*|bid.rigg\w*|brib\w*|kickback\w*|bankrupt\w*|false (?:statements?|declarations?|invoices?|claims?)|money laundering|racketeer\w*|conspir\w* to (?:defraud|steal)|sanctions evasion|export control violations?|criminal (?:charges?|prosecution)|consent decree)\b",re.I)
ACTION = re.compile(r"\b(?:pleads?|pleaded|guilty|convict\w*|sentenc\w*|indict\w*|charg\w*|arrest\w*|settle\w*|agrees?|agreement|judg\w*|sues?|lawsuit|complaint|enforcement|restitution|forfeiture|prosecut\w*|ordered|investigation|violations?)\b",re.I)
# Body-only nexus needs a commercial relationship, not a truck mentioned in an unrelated prosecution.
COMMERCIAL = re.compile(r"\b(?:owner|operator|employee|carrier|broker|shipper|customer|company|companies|business|invoice|bill of lading|shipping services|cargo theft|freight fraud|freight train)\b",re.I)

def plain(value):
    return re.sub(r"\s+", " ", BeautifulSoup(str(value or ""), "html.parser").get_text(" ")).strip()

def release_day(value):
    # DOJ's date field uses epoch seconds at 12:00Z for a calendar date.
    return datetime.fromtimestamp(int(value),UTC).date()

def approved_url(value):
    u=urlsplit(str(value or ""))
    if u.scheme!="https" or u.netloc.lower() not in {"www.justice.gov","justice.gov"} or not re.search(r"/pr/[^/]+",u.path):
        return None
    return urlunsplit(("https","www.justice.gov",u.path.rstrip("/"),"",""))

def is_material(title,body):
    if not ACTION.search(title) or not EVENT.search(title+" "+body):
        return False
    if SECTOR.search(title) and (EVENT.search(title) or EVENT.search(body[:1500])):
        return True
    # Require an enforcement event in the headline and a precise freight-business nexus nearby in the body.
    if not EVENT.search(title):
        return False
    for match in SECTOR.finditer(body):
        context=body[max(0,match.start()-160):match.end()+160]
        if COMMERCIAL.search(context) and EVENT.search(context):
            return True
    return False

def collect(fetch, at=None):
    today=(at or datetime.now(ET)).astimezone(ET).date()
    cutoff=today-timedelta(days=1)
    by_url={}
    previous=None
    complete=False
    for page in range(MAX_PAGES):
        if page:
            time.sleep(0.35)  # DOJ documents a four-request-per-second limit.
        params=urlencode({"sort":"date","direction":"DESC","pagesize":PAGE_SIZE,"page":page,
                          "fields":"title,url,date,uuid,body"})
        raw=fetch(API+"?"+params,timeout=14,attempts=1,
                  request_headers={"Accept":"application/json","User-Agent":"FreightTripwire/1.1 (public DOJ release monitoring)"})
        try:
            payload=json.loads(raw)
        except json.JSONDecodeError as exc:
            kind="empty" if not raw.strip() else ("HTML/XML" if raw.lstrip().startswith("<") else "non-JSON")
            raise ValueError(f"DOJ API {kind} response ({len(raw)} decoded characters); JSON required") from exc
        rows=payload.get("results")
        if not isinstance(rows,list) or payload.get("metadata",{}).get("responseInfo",{}).get("status")!=200:
            raise ValueError("DOJ API response structure changed")
        if not rows:
            if page==0:raise ValueError("DOJ API unexpectedly returned no press releases")
            complete=True
            break
        for row in rows:
            day=release_day(row["date"])
            if previous is not None and day>previous:
                raise ValueError("DOJ API page order changed")
            previous=day
            if day<cutoff:
                complete=True
                break
            if day>today:
                continue
            url=approved_url(row.get("url"))
            headline=plain(row.get("title"))
            if not url or not headline or not row.get("uuid"):
                raise ValueError("DOJ API returned a release without a stable official identity")
            body=plain(row.get("body"))[:18000]
            material=is_material(headline,body)
            # Unrelated releases count as coverage evidence but are never persisted or alerted.
            item={"title":headline,"link":url,"source":API,"published":day.isoformat(),
                  "doj_release_date":day.isoformat(),"doj_uuid":row["uuid"],"doj_material":material,
                  "summary":body[:1100] if material else "", "title_dedupe_group":"doj-freight",
                  "publication_time_basis":"DOJ calendar release date; exact posting time unverified"}
            if material or url not in by_url:
                by_url[url]=item
        if complete or len(rows)<PAGE_SIZE:
            complete=True
            break
    if not complete:
        raise ValueError("DOJ API bounded date-window pagination incomplete; coverage not verified")
    return list(by_url.values())

def label(item):
    if item.get("source")==API and item.get("doj_material") and approved_url(item.get("link")):
        return ("P2","U.S. Department of Justice","PRIMARY SOURCE — DOJ freight enforcement; newly observed, release date only")
    return None

def date_probe(value):
    # Source-specific completeness check; this is a date, not a publication timestamp.
    try:return datetime.strptime(value,"%Y-%m-%d").date()
    except (ValueError,TypeError):return None

def first_observation_freshness(item,max_age,at=None):
    """Source-only age guard for a date-only release observed between two successful bounded scans."""
    if item.get("source")!=API or not item.get("doj_release_date"):
        return None
    at=at or datetime.now(UTC)
    try:
        previous=datetime.fromisoformat(item["doj_observed_after"])
        observed=datetime.fromisoformat(item["doj_observed_at"])
        day=date_probe(item["doj_release_date"])
        if not previous.tzinfo or not observed.tzinfo or not day:
            return "unverified_publication_time"
    except (KeyError,ValueError,TypeError):
        return "unverified_publication_time"
    if day != observed.astimezone(ET).date() or item.get("published")!=day.isoformat():
        return "stale"
    if not previous<=observed<=at or (at-previous).total_seconds()>max_age*60:
        return "unverified_publication_time"
    return "fresh"
