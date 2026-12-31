"""Bounded discovery of new federal civil complaints, not legal findings.

No authenticated PACER calls or document purchases. Native RSS entries contain
court-supplied event timestamps. RECAP's Atom "published" midnight is only the
document date; use the existing bounded first-observation check. Search feeds
are capped and incomplete, and case metadata may not disclose the merits.
"""
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, urlsplit
import re
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup

PREFIX = "official:court:filings-"
CL = "https://www.courtlistener.com/feed/search/"
COURTS = {
    "tned": "Eastern District of Tennessee",
    "txnd": "Northern District of Texas",
    "ohnd": "Northern District of Ohio",
}
# These bounded queries returned real document results in the public RSS pilot.
GROUPS = {
    "brokers": ("Steam Logistics", "Total Quality Logistics", "C.H. Robinson", "Hub Group"),
    "truckload": ("J.B. Hunt", "Schneider", "Landstar", "RXO"),
    "ltl": ("Old Dominion", "XPO", "Estes Express", "Saia"),
    "rail": ("BNSF", "Union Pacific", "Norfolk Southern", "CSX"),
}
CL_PATH = re.compile(r"/docket/(\d+)/1/([a-z0-9-]+)/")
CIVIL = re.compile(r"^(\d+:[0-9]{2}-cv-\d+)(?:-[A-Z0-9-]+)?\s+(.+)$", re.I)
EXACT = {
    "BNSF Railway": "BNSF", "Union Pacific Railroad": "Union Pacific",
    "Norfolk Southern Railway": "Norfolk Southern", "CSX Transportation": "CSX",
    "J.B. Hunt Transport": "J.B. Hunt", "J.B. Hunt Transport Services": "J.B. Hunt",
    "C.H. Robinson Worldwide": "C.H. Robinson", "Schneider National": "Schneider",
    "Old Dominion Freight Line": "Old Dominion", "Estes Express Lines": "Estes Express",
    "Saia Motor Freight Line": "Saia", "Landstar System": "Landstar",
}
ISSUE = re.compile(r"\b(?:freight charges|shipping charges|unpaid invoices?|demurrage|detention charges|admiralty|shipping act|Carmack|cargo (?:loss|theft|fraud)|antitrust|broker liability|bankruptcy|chapter 11|freight fraud|breach of contract|trade secrets|non.solicitation|injunction|class action)\b", re.I)
ROUTINE = re.compile(r"\b(?:social security|personal injury|motor vehicle accident|auto negligence|slip.and.fall|individual employment discrimination)\b", re.I)
CORPORATE = re.compile(r"\b(?:LLC|L\.L\.C\.|Inc\.?|Incorporated|Corp\.?|Corporation|Ltd\.?|Limited|Company)\b", re.I)

def native_url(code):
    return "https://ecf." + code + ".uscourts.gov/cgi-bin/rss_outside.pl"

def cl_url(group):
    q = "(" + " OR ".join('caseName:"'+x+'"' for x in GROUPS[group]) + ") AND description:complaint"
    return CL + "?" + urlencode({"type": "r", "q": q, "order_by": "dateFiled desc"})

def sources():
    return [(PREFIX+code,native_url(code),False) for code in COURTS] + [(PREFIX+"recap-"+g,cl_url(g),False) for g in GROUPS]

def plain(s):
    return re.sub(r"\s+", " ", BeautifulSoup(s or "", "html.parser").get_text(" ", strip=True)).strip()

def norm(s):
    from court_freight import normalize
    return normalize(s)

def candidate(caption, text, cfg):
    """A named watched corporation as plaintiff, or material commercial context
    or a corporate opponent. Never treat a bare surname as the watched company."""
    sides = re.split(r"\s+v\.?\s+", caption, maxsplit=1, flags=re.I)
    if len(sides)!=2 or ROUTINE.search(caption+" "+text):
        return None
    aliases = {norm(x):x for x in cfg.get("companies", [])}
    aliases.update({norm(x):v for x,v in EXACT.items() if v in cfg.get("companies", [])})
    ambiguous = {x.casefold() for x in cfg.get("ambiguous_company_names", [])} | {"schneider", "cn"}
    commercial = bool(ISSUE.search(text))
    for role, side in enumerate(sides):
        alias = aliases.get(norm(side))
        if not alias:
            continue
        if norm(side)==norm(alias) and (alias.casefold() in ambiguous or len(norm(alias).split())==1):
            if not CORPORATE.search(side) or alias.casefold()=="cn":
                continue
        if role==0 or commercial or CORPORATE.search(sides[0]):
            return alias
    return None

def native_link_ok(link,code):
    u=urlsplit(link)
    return u.scheme=="https" and u.netloc=="ecf."+code+".uscourts.gov" and u.path=="/cgi-bin/DktRpt.pl" and u.query.isdigit() and not u.fragment

def recap_link_ok(link):
    u=urlsplit(link)
    return u.scheme=="https" and u.netloc=="www.courtlistener.com" and CL_PATH.fullmatch(u.path) and not (u.query or u.fragment)

def safe_link(item):
    # Source supplied these exact links. No automatic visit to authentication or
    # fee-bearing PACER reports, and no arbitrary external redirects.
    source=item.get("source","")
    link=item.get("link","")
    if item.get("court_filing_kind")=="native":
        return any(source==native_url(code) and native_link_ok(link,code) for code in COURTS)
    if item.get("court_filing_kind")=="recap":
        return source in {cl_url(g) for g in GROUPS} and bool(recap_link_ok(link))
    return False

def group_for(code,day):
    return "court-new-complaint:"+code+":"+day

def parse_native(raw,code,cfg):
    root=ET.fromstring(raw)
    channel=root.find("channel")
    if root.tag!="rss" or channel is None or code not in COURTS:
        raise ValueError("Invalid federal filing feed")
    if COURTS[code].casefold() not in channel.findtext("title","").casefold() or channel.findtext("link","").rstrip("/")!="https://ecf."+code+".uscourts.gov":
        raise ValueError("Federal filing feed identity mismatch")
    out=[]
    for row in channel.findall("item"):
        title=plain(row.findtext("title",""))
        link=row.findtext("link","").strip()
        stamp=row.findtext("pubDate","").strip()
        dt=parsedate_to_datetime(stamp)
        if not title or not dt.tzinfo:
            raise ValueError("Missing court filing identity or timestamp")
        m=CIVIL.fullmatch(title)
        desc=row.findtext("description","")
        soup=BeautifulSoup(desc,"html.parser")
        event=plain(desc)
        doc=soup.find("a")
        is_complaint=bool(m and re.match(r"^\[Complaint\]",event,re.I) and doc and doc.get_text(strip=True)=="1")
        company=candidate(m[2],event,cfg) if is_complaint else None
        if company and not native_link_ok(link,code):
            raise ValueError("Unexpected native docket link")
        if company:
            caption=m[2]
            from court_freight import ET_ZONE
            day=dt.astimezone(ET_ZONE).date().isoformat()
            out.append({"title":caption,"link":link,"source":native_url(code),"published":stamp,
                        "court_time_kind":"native_event","court_filing_kind":"native","court_file_date":day,
                        "court_company":company,"court_material":True,
                        "primary_item_id":"new-case:"+code+":"+m[1].lower(),
                        "title_dedupe_group":group_for(code,day),
                        "summary":f"New civil complaint, {COURTS[code]}, case {m[1]}. Subject, claim amount and merits not verified. Docket link may require PACER login and fees; no paid access used.",
                        "publication_time_basis":"Official court RSS docket-entry timestamp"})
        else:
            # Valid unrelated items demonstrate feed retrieval, not alert eligibility.
            out.append({"title":title,"link":link,"source":native_url(code),"published":stamp,"court_material":False})
    return out

def cl_code(author):
    # Only explicitly mapped courts can use cross-source title dedupe.
    return {"district court, e.d. tennessee":"tned","district court, n.d. texas":"txnd",
            "district court, d. new jersey":"njd","district court, n.d. ohio":"ohnd"}.get(author.casefold())

def parse_recap(raw,group,cfg):
    root=ET.fromstring(raw)
    if root.tag!="{http://www.w3.org/2005/Atom}feed" or root.findtext("{*}title")!="CourtListener.com Custom Search Feed":
        raise ValueError("Invalid CourtListener custom search feed")
    rows=root.findall("{*}entry")
    out=[]
    for row in rows:
        caption=plain(row.findtext("{*}title",""))
        author=plain(row.findtext("{*}author/{*}name",""))
        a=row.find("{*}link")
        link=a.get("href","") if a is not None else ""
        stamp=row.findtext("{*}published","")
        dt=datetime.fromisoformat(stamp)
        if not caption or not author or not dt.tzinfo or urlsplit(link).netloc!="www.courtlistener.com":
            raise ValueError("CourtListener entry metadata invalid")
        day=dt.date().isoformat()
        body=plain(row.findtext("{*}summary",""))
        m=CL_PATH.fullmatch(urlsplit(link).path)
        company=candidate(caption,body,cfg) if m and recap_link_ok(link) else None
        entry={"title":caption,"link":link,"source":cl_url(group),"published":day,
               "court_material":bool(company)}
        if company:
            entry.update(court_company=company,court_filing_kind="recap",court_time_kind="date_only",
                         court_file_date=day,primary_item_id="new-case:recap:"+m[1],
                         summary=f"RECAP first-document complaint search match, {author}, document date {day}. Allegations and amount not verified. {body[:450]}",
                         publication_time_basis="RECAP document date only; indexing time unverified")
            code=cl_code(author)
            if code:entry["title_dedupe_group"]=group_for(code,day)
        out.append(entry)
    return out

def collect(source_id,source,fetch,cfg):
    code=source_id.removeprefix(PREFIX)
    headers={"User-Agent":"Freight Tripwire public court feed reader","Accept":"application/rss+xml, application/atom+xml, application/xml, text/xml"}
    if code in COURTS and source==native_url(code):
        return parse_native(fetch(source,timeout=15,attempts=1,request_headers=headers),code,cfg)
    if code.startswith("recap-") and code[6:] in GROUPS and source==cl_url(code[6:]):
        return parse_recap(fetch(source,timeout=15,attempts=1,request_headers=headers),code[6:],cfg)
    raise ValueError("Unknown filing feed")
