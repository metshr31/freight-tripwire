"""Bounded primary-record retrieval and extractive shipper triage for FreightFiles.

An excerpt is not a legal interpretation; no dollar impacts are invented. Review
all recent Desk listings, even low-impact ones; notify only material verified leads.
"""
from datetime import datetime, timedelta, timezone
from io import BytesIO
from urllib.parse import urlsplit, urljoin
from urllib.request import Request, build_opener, HTTPRedirectHandler
from concurrent.futures import ThreadPoolExecutor
import re
import json
from bs4 import BeautifulSoup
from publisher_policy import checked_network_url, require_allowed
import socket
import freightfiles as ff

MAX_BYTES = 6_000_000
MAX_PAGES = 40
MAX_REVIEWS = 24
MAX_TEXT = 180_000
UTC = timezone.utc
# Known government publisher endpoints; the host must match exactly. An
# environment with a trusted HTTP proxy may not expose local DNS. The proxy
# still resolves these exact official destinations. All other hosts must pass
# the normal public-DNS check; no arbitrary host or IP fallback.
KNOWN_OFFICIAL = frozenset({
    "www.govinfo.gov", "www.federalregister.gov", "federalregister.gov",
    "public-inspection.federalregister.gov", "www.justice.gov", "justice.gov",
    "www.transportation.gov", "www.whitehouse.gov", "mgaleg.maryland.gov",
    "iowadot.gov", "www.vdot.virginia.gov", "www.supremecourt.ohio.gov",
    "media.cadc.uscourts.gov", "search.txcourts.gov", "www.regulations.gov",
    "www.sanbernardino.gov", "governor.wv.gov", "www.governor.virginia.gov",
    "news.sd.gov", "wpadmin-prd.njsp.njoag.gov",
})

def checked_primary(url):
    if not ff.approved_primary(url):
        raise ValueError("Not an approved public primary link")
    try:
        checked_network_url(url)
    except socket.gaierror:
        from urllib.request import getproxies
        u=urlsplit(url)
        if u.netloc not in KNOWN_OFFICIAL or not getproxies().get("https"):
            raise
        require_allowed(url)
    return url

class OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not ff.approved_primary(newurl):
            raise ValueError("Unapproved primary redirect")
        checked_primary(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def download(url):
    if not ff.approved_primary(url):
        raise ValueError("Not an approved public primary link")
    checked_primary(url)
    request = Request(url, headers={"User-Agent":"Freight Tripwire public primary-document reader", "Accept":"text/html,application/pdf,*/*;q=0.5"})
    with build_opener(OfficialRedirect()).open(request, timeout=9) as response:
        resolved = response.geturl()
        if not ff.approved_primary(resolved):
            raise ValueError("Unapproved final primary URL")
        raw = response.read(MAX_BYTES+1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Primary exceeds bounded byte limit")
    return raw, resolved

def document_text(raw, url):
    if raw.startswith(b"%PDF"):
        from pypdf import PdfReader
        reader=PdfReader(BytesIO(raw))
        parts=[p.extract_text() or "" for p in reader.pages[:MAX_PAGES]]
        body=" ".join(" ".join(p.split()) for p in parts)
        return body[:MAX_TEXT], ("partial" if len(reader.pages)>MAX_PAGES or len(body)>MAX_TEXT else "read")
    soup=BeautifulSoup(raw,"html.parser")
    node=next((found for selector in ("#fulltext_content_area","#fulltext-content",".document-content","article","pre","main") if (found:=soup.select_one(selector)) is not None),None)
    if not node:
        raise ValueError("No primary document body")
    for bad in node.select("script,style,nav,footer,form,.navigation"):
        bad.decompose()
    body=" ".join(node.get_text(" ",strip=True).split())
    if re.search(r"^(?:access denied|forbidden|sign in|verify you are human|just a moment)",body,re.I):
        raise ValueError("Primary body unavailable")
    return body[:MAX_TEXT], ("partial" if len(body)>MAX_TEXT else "read")

def primary_document(url, reader=download, fetch=None):
    # GovInfo court detail page is metadata, not the opinion. Use official PDF
    # only when both package and exact granule were supplied by the source link.
    u=urlsplit(url)
    if fetch and u.hostname in {"www.federalregister.gov","federalregister.gov","public-inspection.federalregister.gov"}:
        m=re.search(r"(?:^|/)(\d{4}-\d{5})(?:/|\.pdf$|$)",u.path)
        if m:
            number=m[1]
            try:
                metadata=json.loads(fetch("https://www.federalregister.gov/api/v1/documents/"+number+".json",timeout=10,attempts=1))
                if metadata.get("document_number")!=number:raise ValueError("FR document identity mismatch")
                day=metadata["publication_date"];raw_url=metadata.get("raw_text_url","")
                expected="https://www.federalregister.gov/documents/full_text/text/"+day.replace("-","/")+"/"+number+".txt"
                if raw_url==expected:
                    body=" ".join(fetch(raw_url,timeout=12,attempts=1).split())
                    if len(body)>180 and not body.startswith("<"):
                        return body[:MAX_TEXT],("partial" if len(body)>MAX_TEXT else "read"),raw_url
                pdf=metadata.get("pdf_url")
                if pdf=="https://www.govinfo.gov/content/pkg/FR-"+day+"/pdf/"+number+".pdf":
                    url=pdf
            except Exception:
                # If the issue has not published, the public-inspection PDF
                # remains the official available document, not a final rule.
                if "/public-inspection/" in u.path:
                    url="https://public-inspection.federalregister.gov/"+number+".pdf"
            u=urlsplit(url)
    if u.hostname=="www.govinfo.gov":
        m=re.fullmatch(r"/app/details/(USCOURTS-[A-Za-z0-9_-]+)/([A-Za-z0-9_-]+)",u.path)
        if m and m[2].startswith(m[1]+"-"):
            url="https://www.govinfo.gov/content/pkg/"+m[1]+"/pdf/"+m[2]+".pdf"
    raw,resolved=reader(url)
    # Public-inspection index contains a document link rather than the document.
    if urlsplit(resolved).hostname in {"www.federalregister.gov","federalregister.gov"} and "/public-inspection/" in urlsplit(resolved).path and not raw.startswith(b"%PDF"):
        soup=BeautifulSoup(raw,"html.parser")
        number=re.search(r"/public-inspection/(20\d\d-\d{5})",resolved)
        urls=[urljoin(resolved,a["href"]) for a in soup.select("a[href]")]
        matches=[x for x in urls if number and number[1] in x and urlsplit(x).hostname=="public-inspection.federalregister.gov" and urlsplit(x).path.endswith(".pdf")]
        if not matches:
            raise ValueError("Public inspection document PDF not located")
        raw,resolved=reader(matches[0])
    if urlsplit(resolved).path.rstrip("/") in {"","/njoem"}:
        raise ValueError("General agency landing page; controlling document not identified")
    body,status=document_text(raw,resolved)
    if len(body)<180:
        raise ValueError("Primary text insufficient; manual document review needed")
    return body,status,resolved

TOPICS = [
    (r"joint.employer|wage.and.hour|staffing|misclassif", "Labor/contract compliance", "Review dedicated-fleet, staffing and subcontractor control obligations; actual exposure depends on the contract and work arrangements."),
    (r"carmack|broker transparency|broker compliance|negligent.hiring|broker.contract|broker.carrier|liability|double.broker|cargo (?:loss|theft|fraud)|invoice fraud|defamation", "Carrier/broker risk and contracts", "Review tender screening, indemnity, cargo claims and broker/carrier contracts; distinguish a case-specific ruling from controlling law."),
    (r"connected.vehicle|vehicle security|vehicle tech|heavy.duty engine|diesel emission", "Fleet and procurement costs", "Review asset and carrier procurement timelines, equipment eligibility and potential rate pass-through; exposure depends on affected equipment."),
    (r"tolls?|trailer owners?|accessorial", "Direct costs/accessorials", "Check trailer ownership, tow records and toll responsibility on affected lanes; exposed movements rather than all annual loads drive cost."),
    (r"cdl|driver|hours.of.service|eld|licens", "Carrier capacity and compliance", "Check impacted carrier/driver eligibility, backup capacity and tender acceptance; local or individual actions may have limited network impact."),
    (r"route|road|highway|interstate|closure|corridor", "Lane service and routing", "Check affected lanes, equipment restrictions, route miles and delivery windows; compare alternative carriers/routes."),
    (r"intermodal|rail|ltl|truckload|freight|carrier|broker", "Freight procurement", "Check carrier service, rates, liability and operational exposure on affected freight flows."),
]
SIGNALS=re.compile(r"\b(?:effective|shall|must|required|prohibit|liability|granted|denied|affirmed|reversed|dismissed|conclude|holding|deadline|applies|exempt|requirement|amended|toll|trailers?|motor carriers?|truck|freight|broker|joint employer|connected vehicle|commercial driver)\b",re.I)
ROUTINE=re.compile(r"\b(?:checkpoint|individual driver|storm power crews|registration appeal|contact email|technical correction|rejects? carrier tied|closes another carrier.s case|orders ice to release|mirror.camera exemption|military cdl test waiver|emergency.*lifted|paperwork review)\b",re.I)
SHIPPER_EXCLUDE=re.compile(r"\b(?:exemption comments due|military cdl|mirror.camera exemption|carrier.s case|rejects? carrier tied|individual driver|qualification of drivers|checkpoint|orders ice to release|paperwork review|training grant)\b",re.I)
SHIPPER_ADDITIONS=re.compile(r"\b(?:trailer owners? now liable|video tolls?|connected vehicle security|truck length limit|truck restriction|cdl fraud crackdown|joint.employer|hazmat harmonization)\b",re.I)
BROAD_SCOPE=re.compile(r"\b(?:final rule|becomes law|signed|now liable|nationwide|joint.employer|broker transparency|carmack|double.brokering|freight fraud|major|merger|bankrupt|toll rates|regulation|rulemaking)\b",re.I)

def impact(item):
    text=item["title"]+" "+item.get("summary","")
    # A regulatory change is not inherently high impact for an asset-light
    # shipper purchasing ordinary freight carriage. The Dec. 29, 2026 DOL
    # joint-employer rule is a conditional contract/control issue.
    if (re.search(r"\bjoint.employer\b",item["title"],re.I) and
        re.search(r"\b(?:DOL|Labor Department|Department of Labor|wage.and.hour|wage claims)\b",item["title"],re.I)):
        return ("Labor/contract compliance",
                "LOW for ordinary freight purchases; MODERATE only for dedicated fleets or direct control over driver employment",
                "Review arrangements involving actual hiring, firing, pay or work-schedule control. Ordinary pickup/delivery requirements alone do not establish joint employment; no immediate rate or capacity effect established.")
    scope="LOW — routine/local/individual matter; no broad shipper effect established"
    advice="Log for completeness; avoid generalizing from a single case or enforcement action."
    category="Other"
    for pattern,name,action in TOPICS:
        if re.search(pattern,text,re.I):
            category,advice=name,action
            scope="REVIEW — conditional shipper exposure; editorial impact not yet established"
            if BROAD_SCOPE.search(text):
                scope="REVIEW — broad policy/precedent; verify practical shipper exposure before assigning an impact rating"
            if re.search(r"\b(?:Maryland|Iowa|VDOT|Virginia|West Virginia|New Jersey|Route \d+|court denies negligent.hiring|exemption comments)\b",item["title"],re.I):
                scope="REVIEW — geographically or operationally limited; assess affected loads"
            if ROUTINE.search(text):
                scope="LOW — routine/local/individual matter; no broad shipper effect established"
            break
    return category,scope,advice

def excerpt(body, item):
    # Extract a short verbatim passage around a substantive signal, avoiding
    # the publisher's own dek. Keep evidence visibly separate from interpretation.
    terms=set(re.findall(r"[a-z][a-z-]{4,}",item["title"].casefold()))-{"court","against","under","freight","carrier","trucks","truck","state","states","new","case","rules","rule"}
    chunks=re.split(r"(?<=[.!?])\s+",body)
    def score(s):
        return len(set(re.findall(r"[a-z][a-z-]{4,}",s.casefold())) & terms)*3 + len(SIGNALS.findall(s))
    plausible=[s for s in chunks if 45<=len(s)<=800 and SIGNALS.search(s)]
    if plausible: return max(plausible,key=score)[:320]
    m=SIGNALS.search(body)
    return body[max(0,m.start()-65):m.start()+255] if m else body[:320]

def one(item,fetch,reader=download):
    item=dict(item)
    shipper_eligible=(ff.material(item["title"],item.get("summary","")) or bool(SHIPPER_ADDITIONS.search(item["title"]))) and not SHIPPER_EXCLUDE.search(item["title"])
    item["ff_review_at"]=datetime.now(UTC).isoformat()
    item["ff_review_version"]="3"
    category,scope,advice=impact(item)
    item.update(ff_impact_category=category,ff_impact=scope,ff_shipper_action=advice,
                ff_review_status="unavailable",ff_material=False)
    try:
        item=ff.parse_details(fetch(item["link"],timeout=10,attempts=1),item,fetch)
        primary=item.get("ff_primary_url")
        if not primary:
            item.update(ff_review_status="no_public_primary",ff_material=False)
            return item
        body,status,resolved=primary_document(primary,reader,fetch)
        if re.search(r"(?i)\bH\.\s*R\.\s*8730\b",item.get("ff_primary_number") or "") and re.search(r"(?i)\b(?:H\.\s*R\.\s*)?8730\b",body) and (urlsplit(primary).hostname=="www.whitehouse.gov" or "BILLS-119hr8730enr" in primary):
            item["ff_primary_identity"]="law:119:hr8730"
        item.update(ff_review_status=status,ff_primary_resolved=resolved,ff_primary_excerpt=excerpt(body,item))
        # Keep the alert narrowly focused on material issues; the review ledger
        # retains every verified original Desk story regardless of push eligibility.
        item["ff_material"]=shipper_eligible and not scope.startswith("LOW") and bool(SIGNALS.search(body))
        if item["ff_material"]:
            item["summary"]="Primary document: "+resolved+"\nEvidence: "+item["ff_primary_excerpt"]
        return item
    except Exception as exc:
        item.update(ff_review_status="unavailable",ff_review_error=type(exc).__name__,ff_material=False)
        return item

def refresh_cached(item, old):
    result=dict(old)
    category,scope,advice=impact(item)
    result.update(ff_review_version="3",ff_impact_category=category,ff_impact=scope,ff_shipper_action=advice)
    result["ff_material"]=bool(old.get("ff_material")) and not scope.startswith("LOW")
    if old.get("ff_review_status") in {"read","partial"}:
        result["summary"]="Primary document: "+str(old.get("ff_primary_resolved") or old.get("ff_primary_url") or "")+"\nEvidence: "+str(old.get("ff_primary_excerpt") or "")
    return result

def collect(fetch, cached=None, at=None, reader=download):
    at=at or datetime.now(UTC)
    today=at.astimezone(ff.ET).date()
    cutoff=today-timedelta(days=6)
    # The original collector already validates listing identity. Use its list
    # extraction without opening articles or applying headline-only selection.
    rows=ff.collect(fetch,at=at,listing_only=True)
    cached=cached or {}
    recent=[r for r in rows if cutoff<=ff.probe(r["published"])<=today]
    out=[]; pending=[]
    for item in recent:
        old=cached.get(item["link"],{})
        if old.get("title")==item["title"] and old.get("published")==item["published"] and (old.get("ff_review_version") in {"2","3"} or old.get("ff_review_status") in {"read","partial"}):
            try:
                delay=timedelta(hours=24 if old.get("ff_review_status") in {"read","partial","no_public_primary"} else 3)
                if at-datetime.fromisoformat(old["ff_review_at"]) < delay:
                    out.append(refresh_cached(item,old)); continue
            except (KeyError,TypeError,ValueError): pass
        pending.append(item)
    # Review a bounded queue, newest first; completed reviews are cached so older deferred items progress.
    pending.sort(key=lambda x:(x["published"],x["link"]), reverse=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        out.extend(pool.map(lambda item:one(item,fetch,reader),pending[:MAX_REVIEWS]))
    for item in pending[MAX_REVIEWS:]:
        out.append(dict(item,ff_review_status="deferred",ff_material=False))
    by_link={x["link"]:x for x in out}
    dedup=set()
    for item in rows:
        r=by_link.get(item["link"])
        if not r:continue
        identity=r.get("ff_primary_identity") or r.get("ff_fr_number") or r.get("ff_primary_resolved")
        if r.get("ff_material") and identity:
            if identity in dedup:r["ff_material"]=False
            else:dedup.add(identity)
    return [by_link.get(item["link"],item) for item in rows]
