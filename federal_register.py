"""Federal Register full-issue and upstream discovery, independent of agency RSS."""
import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
PI = "https://www.federalregister.gov/api/v1/public-inspection-documents/current.json"
ISSUE = "https://www.federalregister.gov/api/v1/documents.json"
CORE = {"surface-transportation-board","federal-railroad-administration",
        "federal-motor-carrier-safety-administration","federal-maritime-commission"}
CROSS = {"transportation-department","maritime-administration","federal-highway-administration",
         "pipeline-and-hazardous-materials-safety-administration","customs-and-border-protection-bureau",
         "international-trade-administration","industry-and-security-bureau","trade-representative-office-of-united-states",
         "labor-department","occupational-safety-and-health-administration",
         "national-labor-relations-board","coast-guard"}
FREIGHT = re.compile(r"\b(?:freight|intermodal|trucking|truck(?: drivers?| trailers?| tractors?| congestion| traffic| parking| transportation| turn(?:around)? times?| platoon\w*| weight\w*)|heavy[- ]duty trucks?|commercial trucks?|tractor[- ]trailers?|railcars?|truckload|less[- ]than[- ]truckload|hazardous materials transportation|motor carriers?|commercial motor vehicles?|railroads?|railway|rail carriers?|rail transportation|rail service|cargo|marine terminals?|container terminals?|containerized|ocean carriers?|shipping act|drayage|chassis|semi[- ]trailers?|commercial trailers?|intermodal containers?|ports? of (?:los angeles|long beach|new york|new jersey|savannah|houston|charleston|oakland|baltimore|norfolk)|port congestion)\b", re.I)
EVENT = re.compile(r"\b(?:investigat\w*|enforcement|final rule|proposed rule|rulemaking|orders?|decisions?|petition|exemptions?|waivers?|acquisition|merger|consolidation|abandonment|discontinuance|rail line|tariff\w*|duties|duty|sanctions?|strike|lockout|misclassification|wages?|suspend\w*|revoke\w*|revocation|closure|restriction\w*|permit\w*|compliance|demurrage|detention|traffic mitigation|notice of agreements filed|complaint\w*|service interruption|safety standard\w*|hazardous materials|request for (?:public )?comments)\b", re.I)
ROUTINE = re.compile(r"performance review board|sunshine act|privacy act|agency information collection|paperwork reduction act|advisory committee meeting|airworthiness directive|establishment of class [a-g] airspace|exemption application: qualification of drivers; (?:hearing|vision|diabetes)", re.I)
DOC = re.compile(r"\d{4}-\d{5}")

def day_now():
    return datetime.now(ET).date().isoformat()

def previous_weekday(at=None):
    date=(at or datetime.now(ET)).astimezone(ET).date()-timedelta(days=1)
    while date.weekday()>=5: date-=timedelta(days=1)
    return date.isoformat()

def document_number(item):
    if not isinstance(item, dict):
        return None
    explicit = item.get("fr_document_number") or item.get("fmc_document_number")
    if isinstance(explicit,str) and DOC.fullmatch(explicit):
        return explicit
    try:
        u = urlsplit(item.get("link","") or "")
    except (ValueError,TypeError):
        return None
    if u.hostname in {"www.federalregister.gov","federalregister.gov","public-inspection.federalregister.gov","www.govinfo.gov","govinfo.gov"}:
        m = re.search(r"(?:^|/)(\d{4}-\d{5})(?:/|\.pdf$|$)", u.path)
        if m:
            return m.group(1)
    return None

def issue_url(day):
    fields = ("title","type","abstract","document_number","html_url","pdf_url","publication_date","agencies","raw_text_url")
    return ISSUE + "?" + urlencode([("conditions[publication_date][is]",day),("per_page",1000)]+[("fields[]",x) for x in fields])

def results(payload):
    data = json.loads(payload)
    count = data.get("count")
    rows = data.get("results", [] if count == 0 else None)
    if not isinstance(count,int) or not isinstance(rows,list) or len(rows)!=count:
        raise ValueError("Federal Register response is malformed or incomplete (pagination)")
    return rows

def targeted_text(row, fetch, normalize, *, inspection):
    url = row.get("raw_text_url") or ""
    p = urlsplit(url)
    number = row["document_number"]
    if inspection:
        digits = number.replace("-","")
        path = "/public-inspection/raw_text/" + digits[:3]+"/"+digits[3:6]+"/"+digits[6:]+".txt"
    else:
        path = "/documents/full_text/text/"+row["publication_date"].replace("-","/")+"/"+number+".txt"
    if p.scheme!="https" or p.hostname!="www.federalregister.gov" or p.path!=path or p.query or p.fragment:
        return ""
    return normalize(fetch(url,timeout=8,attempts=1))[:18000]

def classify(title, abstract, kind, agencies):
    text = title+" "+abstract
    if ROUTINE.search(title):
        return False
    # Include freight-specific regulations even if the issuing agency is not on a watchlist.
    if FREIGHT.search(text) and (EVENT.search(text) or kind in {"Rule","Proposed Rule"}):
        return True
    if "pipeline-and-hazardous-materials-safety-administration" in agencies and re.search(r"hazardous materials",title,re.I) and kind in {"Rule","Proposed Rule"}:
        return True
    # Core freight agencies use sector-specific titles lacking explicit freight vocabulary.
    if set(agencies)&CORE and (kind in {"Rule","Proposed Rule"} or EVENT.search(text)):
        return True
    return False

def parse(payload, fetch, normalize, *, inspection=False, day=None):
    rows = results(payload)
    output=[]
    # Bound additional body requests; report any lack of body evidence rather than inventing it.
    body_requests=0
    for row in rows:
        agencies=[a.get("slug") for a in row.get("agencies",[]) if a.get("slug")]
        # Dedicated FMC public-inspection reader remains independently monitored.
        if inspection and "federal-maritime-commission" in agencies:
            continue
        number=row.get("document_number","")
        title=normalize(row.get("title",""))
        kind=row.get("type","")
        if not DOC.fullmatch(number) or not title:
            raise ValueError("Federal Register document missing number or title")
        summary=normalize(row.get("abstract") or row.get("excerpts") or "")
        if inspection:
            filed=row.get("filed_at","")
            try:
                stamp=datetime.fromisoformat(filed.replace("Z","+00:00"))
                if stamp.tzinfo is None: raise ValueError()
            except (ValueError,AttributeError):
                raise ValueError("Missing official inspection filing timestamp")
            link=row.get("pdf_url","")
            if urlsplit(link).scheme!="https" or urlsplit(link).hostname!="public-inspection.federalregister.gov" or urlsplit(link).path!="/"+number+".pdf":
                raise ValueError("Unexpected inspection PDF URL")
            published=filed
        else:
            if row.get("publication_date")!=day:
                raise ValueError("Daily issue contains unexpected publication date")
            link=row.get("html_url","")
            p=urlsplit(link)
            if p.scheme!="https" or p.hostname!="www.federalregister.gov" or not p.path.startswith("/documents/"+day.replace("-","/")+"/"+number+"/"):
                raise ValueError("Unexpected published document URL")
            published=day
        # Read bodies for freight agencies or freight-relevant headings when abstracts are absent.
        body_status = "not_needed"
        if not summary and not ROUTINE.search(title) and (set(agencies)&CORE or (set(agencies)&CROSS and EVENT.search(title)) or FREIGHT.search(title)):
            if body_requests < 30:
                body_requests+=1
                try:
                    summary=targeted_text(row, fetch, normalize, inspection=inspection)
                    body_status="read" if summary else "unavailable"
                except Exception:
                    body_status="unavailable"
            else:
                body_status="limit"
        material=classify(title,summary,kind,agencies)
        entry={"title":title,"summary":summary[:1400],"link":link,"source":PI if inspection else ISSUE,
               "published":published,"fr_document_number":number,"fr_material":material,
               "fr_agencies":agencies,"fr_type":kind,"fr_body_status":body_status,"fr_pass":"inspection" if inspection else "published_issue"}
        if not inspection: entry["fr_issue_date"]=day
        else: entry["publication_time_basis"]="Federal Register public inspection filed_at"
        output.append(entry)
    return output

def label(entry):
    if not entry.get("fr_material"):
        return None
    pass_name="published issue reconciliation (date only; time unavailable)" if entry.get("fr_pass")=="published_issue" else "public inspection (filed time)"
    return ("P2","Federal Register","PRIMARY SOURCE — "+pass_name)

def issue_freshness(entry, at=None):
    if entry.get("fr_pass")!="published_issue" or entry.get("source")!=ISSUE or not entry.get("fr_issue_date"):
        return None
    # Specific owner-approved daily catch-up exception; never synthesize a publication hour.
    today=(at or datetime.now(ET)).astimezone(ET).date().isoformat()
    if entry["fr_issue_date"]==today and entry.get("published")==today:
        return "fresh"
    if entry.get("fr_delayed_checked_day")==today and entry["fr_issue_date"]==previous_weekday(at) and entry.get("published")==entry["fr_issue_date"]:
        return "fresh"
    return "stale"
