"""FreightFiles discovery only: original Desk stories with material shipper impact.
Publisher exposes calendar dates, not exact publication times. Quiet initialization,
bounded first-observation freshness, and source-document identifiers where available.
"""
from datetime import datetime,timedelta,timezone
from urllib.parse import urljoin,urlsplit,urlunsplit
from zoneinfo import ZoneInfo
import re
import xml.etree.ElementTree as ETXML
from bs4 import BeautifulSoup
from publisher_policy import public_url,excluded_url

URL="https://freightfiles.com/latest/"
SOURCE_ID="discovery:freightfiles-desk"
UTC=timezone.utc
ET=ZoneInfo("America/New_York")
MAX_DETAILS=16
ARTICLE=re.compile(r"^/news/[a-z0-9-]+/$")
# A direct shipper consequence: sustained capacity, rates, contracts/liability,
# cargo security, broadly applicable regulation, or major transport disruption.
STRONG=re.compile(r"\b(?:carmack|broker transparency|broker compliance|broker.contracts?|broker.carrier agreements?|cargo (?:theft|loss|fraud|liability)|freight (?:fraud|broker\w*)|shipping invoice fraud|invoice fraud|double.brokering|chameleon carriers?|joint employer|heavy.duty engine|diesel emission|english.proficiency (?:rule|standard|requirement)|rail (?:crews?|service|interchange|strike|merger)|train crews?|intermodal|less.than.truckload|ltl|truckload|hazmat harmonization|hazmat (?:rule|standards)|toll (?:increase|hike|rates?)|truck (?:parking|capacity|insurance|rates?)|truck drivers? (?:shortage|strike)|trucking (?:capacity|rates?|insurance)|motor carrier (?:insurance|liability)|freight rates?|operating authority (?:rule|revocation)|driver (?:misclassification|shortage)|major (?:highway|interstate) closure|statewide (?:road|highway|interstate) closure|closed? i[- ]\d+|i[- ]\d+.*(?:closed|closure)|merger|antitrust|bankruptcy|chapter 11)\b",re.I)
BROAD=re.compile(r"\b(?:rulemaking|rule|sets|cuts|warranty|penalty|deadline|final rule|finalizes?|proposes?|new rule|new (?:test|standard|requirement)|effective|compliance deadline|nationwide|industry.wide|statewide|rates?|contracts?|regulation|order|ruling|court|judgment|act|charges?|fraud|theft|pleads?|sentenc\w*|merger|bankrupt\w*|closure|closes?|strikes?)\b",re.I)
MODE=re.compile(r"\b(?:trucks?|trucking|truckload|ltl|intermodal|railroads?|rail (?:crew|service|interchange)|train crews?|freight|cargo|shippers?|brokers?|carriers?|commercial drivers?)\b",re.I)
LOW=re.compile(r"\b(?:corrects? (?:contact|email|typo)|contact email|registration appeal|closes another carrier.s case|rejects? carrier tied|mirror.camera exemption|military cdl test waivers?|storm power crews?|emergency.*(?:lifted|ends today)|training grant|individual driver|inspection grant|technical correction|minor procedural)\b",re.I)

def text(node):
    return node.get_text(" ",strip=True) if node else ""

def day(value):
    return datetime.strptime(value,"%B %d, %Y").date()

def byline_day(node):
    s=text(node)
    m=re.fullmatch(r"FreightFiles Desk\s*\|\s*(\w+ \d{1,2}, \d{4})",s)
    return day(m[1]) if m else None

def material(headline,dek):
    evidence=headline+" "+dek
    if LOW.search(evidence):return False
    return bool(MODE.search(evidence) and STRONG.search(evidence) and BROAD.search(evidence))

def article_url(value):
    u=urlsplit(urljoin(URL,value or ""))
    if u.scheme=="https" and u.netloc=="freightfiles.com" and ARTICLE.fullmatch(u.path) and not u.query and not u.fragment:
        return "https://freightfiles.com"+u.path
    return None

def approved_primary(value):
    if not public_url(value) or excluded_url(value):return None
    u=urlsplit(value)
    if u.scheme!="https" or u.username or u.password:return None
    # A directly linked public government or court document; no social or media roundups.
    if u.hostname.endswith((".gov",".mil",".uscourts.gov")) or u.hostname in {"www.courtlistener.com","courtlistener.com"}:
        return urlunsplit((u.scheme,u.netloc,u.path,u.query,""))
    return None

def primary_identity(link,number,fetch=None):
    """Stable identities matching specific existing Tripwire primary readers."""
    u=urlsplit(link)
    if u.hostname=="www.supremecourt.ohio.gov":
        m=re.fullmatch(r"/rod/docs/pdf/12/\d{4}/(\d{4}-Ohio-\d+)\.pdf",u.path)
        if m:return "court:ohio:"+m[1],None
    if u.hostname=="media.cadc.uscourts.gov":
        m=re.fullmatch(r"/(?:opinions|judgments)/docs/\d{4}/\d{1,2}/(\d{2}-\d+)-(\d+)\.pdf",u.path)
        if m:return "court:dc:"+m[1]+":"+m[2],None
    if u.hostname=="www.govinfo.gov":
        m=re.fullmatch(r"/app/details/(USCOURTS-caDC-(\d{2})-(\d+))/(USCOURTS-caDC-\d{2}-\d+-\d+)",u.path)
        if m and fetch and m[4].startswith(m[1]+"-"):
            # Use exact uploaded granule's own metadata, not package date or docket alone.
            try:
                meta=ETXML.fromstring(fetch("https://www.govinfo.gov/metadata/granule/"+m[1]+"/"+m[4]+"/mods.xml",timeout=12,attempts=1))
                ns={"m":"http://www.loc.gov/mods/v3"}
                docket=meta.findtext(".//m:docketText",namespaces=ns) or ""
                doc=re.search(r"\[(\d{6,})\]",docket)
                if doc:return f"court:dc:{m[2]}-{int(m[3])}:{doc[1]}",None
            except Exception:
                pass # retain the credited lead, but don't infer cross-source identity
    # GovInfo case-package links alone lack an exact court document number.
    if u.hostname in {"www.justice.gov","justice.gov"} and re.search(r"/pr/[^/]+",u.path):
        return "https://www.justice.gov"+u.path.rstrip("/"),None
    if u.hostname in {"www.federalregister.gov","federalregister.gov","public-inspection.federalregister.gov","www.govinfo.gov"}:
        m=re.search(r"(?:^|/)(20\d{2}-\d{5})(?:/|\.pdf$|$)",u.path)
        if m:return None,m[1]
    return None,None

def parse_details(raw,item,fetch=None):
    soup=BeautifulSoup(raw,"html.parser")
    article=soup.select_one("main article")
    header=article.select_one("header") if article else None
    if not header or text(header.select_one("h1"))!=item["title"] or byline_day(header.select_one(".byline"))!=datetime.fromisoformat(item["published"]).date():
        raise ValueError("FreightFiles article metadata differs from listing")
    box=header.select_one(".srcbox")
    source=box.select_one("a.srclink[href]") if box else None
    primary=approved_primary(source["href"]) if source else None
    if not primary:
        # Original Desk story without a public primary document remains a held lead.
        item["ff_material"]=False
        return item
    fields={text(d.select_one("dt")):text(d.select_one("dd")) for d in box.select("dl > div")}
    identity,frnumber=primary_identity(primary,fields.get("Number",""),fetch)
    item.update(ff_primary_url=primary,ff_primary_identity=identity,ff_fr_number=frnumber,
                ff_primary_number=fields.get("Number"),ff_primary_date=fields.get("Date"),
                ff_primary_type=fields.get("Document"),ff_primary_issuer=fields.get("Issued by"),
                ff_material=True,summary=item["summary"][:350]+"\nUnderlying document: "+primary)
    return item

def collect(fetch,at=None,listing_only=False):
    today=(at or datetime.now(ET)).astimezone(ET).date()
    cutoff=today-timedelta(days=1)
    soup=BeautifulSoup(fetch(URL,timeout=15,attempts=1),"html.parser")
    listing=soup.select_one("main ul.list-page")
    if not listing or text(soup.select_one("main h1"))!="Latest":
        raise ValueError("FreightFiles latest list unavailable")
    rows=listing.select(":scope > li.thumb")
    if not rows:raise ValueError("FreightFiles latest empty")
    out=[];n=0;seen=set()
    for row in rows:
        h=row.select_one("h3 a[href]"); b=row.select_one(".byline")
        if not h or not b:raise ValueError("FreightFiles list row metadata incomplete")
        d=byline_day(b)
        if not d:continue # guest posts/media roundups are not original Desk reports
        url=article_url(h["href"])
        if not url or url in seen:raise ValueError("FreightFiles list article identity invalid or duplicated")
        seen.add(url)
        title=text(h);dek=text(row.select_one("p.dek"))
        item=dict(title=title,link=url,source=URL,published=d.isoformat(),ff_material=False,
                  summary=dek,publication_time_basis="FreightFiles calendar publication date; exact time unavailable")
        if not listing_only and cutoff<=d<=today and material(title,dek):
            n+=1
            if n>MAX_DETAILS:raise ValueError("FreightFiles targeted article bound exceeded")
            item=parse_details(fetch(url,timeout=12,attempts=1),item,fetch)
        out.append(item)
    if not out:raise ValueError("FreightFiles Desk rows unavailable")
    dedup=set()
    for item in out:
        key=item.get("ff_primary_identity") or item.get("ff_fr_number")
        if item.get("ff_material") and key:
            if key in dedup:item["ff_material"]=False
            else:dedup.add(key)
    return out

def label(item):
    if item.get("source")==URL and item.get("ff_material"):
        return "P2","FreightFiles",("PRIMARY DOCUMENT EXCERPT — FreightFiles discovery; potential shipper exposure, exact posting time unknown" if item.get("ff_review_status") in {"read","partial"} else "REPORTED NEWS — FreightFiles; newly observed, calendar date only; primary link supplied")
    return None

def probe(value):
    try:return datetime.strptime(value,"%Y-%m-%d").date()
    except (TypeError,ValueError):return None

def freshness(item,max_age,at=None):
    if item.get("source")!=URL:return None
    at=at or datetime.now(UTC)
    try:
        previous=datetime.fromisoformat(item["ff_observed_after"])
        observed=datetime.fromisoformat(item["ff_observed_at"])
        published=probe(item["published"])
        if not previous.tzinfo or not observed.tzinfo or not published:return "unverified_publication_time"
    except (KeyError,ValueError,TypeError):return "unverified_publication_time"
    if item.get("ff_review_status") in {"read","partial"}:
        # This is a first-observed reviewed lead, not a precise publication
        # time. Catch holiday/weekend posts without republishing old backlog.
        age=(observed.astimezone(ET).date()-published).days
        if published < datetime(2027,1,1).date() or not 0<=age<=6:return "stale"
        if not previous<=observed<=at or (at-observed).total_seconds()>max_age*60:return "unverified_publication_time"
        return "fresh"
    if published!=observed.astimezone(ET).date():return "stale"
    if not previous<=observed<=at or (at-previous).total_seconds()>max_age*60:return "unverified_publication_time"
    return "fresh"
