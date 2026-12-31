"""Official DOT newsroom: date-only notices, strict freight/event screen."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urljoin, urlsplit, urlunsplit
import re
from bs4 import BeautifulSoup

URL = "https://www.transportation.gov/newsroom/press-releases"
SOURCE_ID = "official:usdot-freight"
ET = ZoneInfo("America/New_York")
UTC = timezone.utc
FREIGHT = re.compile(r"\b(?:CDLs?|commercial driver(?:s|[’']s)? licen[cs]es?|commercial motor vehicles?|motor carriers?|FMCSA|truck(?:s|ers?|ing|load)?|freight|intermodal|cargo|drayage|railroads?|freight rail|seaports?|port infrastructure|supply chain|broker transparency|rail safety|grade crossings?|hazardous materials|PHMSA)\b", re.I)
EVENT = re.compile(r"\b(?:invest\w*|fund\w*|grant\w*|award\w*|enforc\w*|regulat\w*|rule\w*|licen[cs]\w*|fraud|compliance|safety|secur\w*|capacity|infrastructure|transparen\w*|restriction\w*|ban\w*|launch\w*|announce\w*|expand\w*|open\w*|clos\w*|suspend\w*|merger|acquisition|tariff\w*|program\w*|legislat\w*|act\b|order\w*|require\w*)\b", re.I)

def probe(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None

def material(title, summary):
    # Require a freight term in the headline, or a substantive freight
    # connection in the publisher's summary. The agency name itself is not freight.
    evidence = title + " " + summary
    return bool(FREIGHT.search(evidence) and EVENT.search(evidence))

def parse(payload):
    soup = BeautifulSoup(payload, "html.parser")
    cards = soup.select("article.node__content")
    if not cards:
        raise ValueError("DOT press release archive has no recognizable articles")
    entries = {}
    for card in cards:
        anchor = card.select_one("h1.node__title a[rel=bookmark]")
        stamp = card.select_one("p.date_format time")
        if not anchor or not stamp:
            raise ValueError("DOT archive card missing headline or displayed date")
        p = urlsplit(urljoin(URL, anchor.get("href", "")))
        if p.scheme != "https" or p.netloc != "www.transportation.gov" or not re.fullmatch(r"/briefing-room/[^/]+", p.path):
            raise ValueError("Unexpected DOT release URL")
        url = urlunsplit((p.scheme,p.netloc,p.path,"",""))
        # Archive datetime uses noon UTC for calendar dates, not a publication
        # instant. Preserve the printed date without inventing a time.
        date = datetime.strptime(stamp.get_text(" ", strip=True), "%B %d, %Y").date().isoformat()
        title = anchor.get_text(" ",strip=True)
        node = card.select_one(".node__body")
        summary = node.get_text(" ",strip=True) if node else ""
        entries[url] = {"title":title,"summary":summary,"link":url,"source":URL,
                        "published":date,"publication_time_basis":"DOT archive displayed date only",
                        "usdot_material":material(title,summary),"community":False}
    return list(entries.values())

def collect(fetch):
    return parse(fetch(URL,timeout=15,attempts=2))

def label(item):
    if item.get("source")==URL and item.get("usdot_material"):
        return ("P2","U.S. Department of Transportation",
                "PRIMARY SOURCE — U.S. DOT; newly observed, publication date only")
    return None

def freshness(item,max_age,at=None):
    if item.get("source")!=URL:
        return None
    at=at or datetime.now(UTC)
    try:
        previous=datetime.fromisoformat(item["usdot_observed_after"])
        observed=datetime.fromisoformat(item["usdot_observed_at"])
        published=probe(item["published"])
        if not previous.tzinfo or not observed.tzinfo or not published:
            return "unverified_publication_time"
    except (KeyError,ValueError,TypeError):
        return "unverified_publication_time"
    if published!=observed.astimezone(ET).date():
        return "stale"
    if not previous<=observed<=at or (at-previous).total_seconds()>max_age*60:
        return "unverified_publication_time"
    return "fresh"
