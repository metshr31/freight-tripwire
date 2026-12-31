"""Bounded public federal appellate judgments/opinions pilot.
Court filing dates are not timestamps; GovInfo timestamps describe package posting,
not case filing. Only targeted party/agency captions get document-level review.
"""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from io import BytesIO
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from zoneinfo import ZoneInfo
import re
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from publisher_policy import require_allowed

ET_ZONE=ZoneInfo("America/New_York")
UTC=timezone.utc
DC="https://media.cadc.uscourts.gov"
GPO="https://www.govinfo.gov"
PREFIX="official:court:"
CIRCUITS=("cadc","ca5","ca6","ca7","ca9")
MAX_DOCS=8
MAX_PDF=3_000_000
AGENCY=re.compile(r"\b(?:FMCSA|Federal Motor Carrier Safety Administration|STB|Surface Transportation Board|FMC|Federal Maritime Commission|Federal Railroad Administration|National Transportation Safety Board)\b",re.I)
FREIGHT=re.compile(r"\b(?:freight|trucking|motor carriers?|railroads?|intermodal|rail carriers?|cargo|shipping act|ocean carriers?|freight brokers?|brokerage|drayage|transportation of (?:goods|property)|49\s*(?:C\.?F\.?R\.?|U\.?S\.?C\.?))\b",re.I)
ISSUE=re.compile(r"\b(?:broker transparency|transaction records|broker(?:age)? compensation|broker.carrier agreement|regulatory waiver|49\s*C\.?F\.?R\.?\s*§?\s*371\.3|cargo (?:theft|fraud|liabilit\w*|loss)|Carmack|freight (?:fraud|broker\w*|rates?|charges?)|shipping act|demurrage|detention charges?|interchange|trackage rights|rail rate|merger|antitrust|price.fix\w*|bankrupt\w*|chapter 11|operating authorit\w*|safety regulation\w*|rulemaking|administrative procedure act|preempt\w*|misclassif\w*|independent contractor|class action|collective bargaining|injunction|arbitration agreement|broker liability|insurance coverage|false claims|contractual waiver)\b",re.I)
ROUTINE=re.compile(r"\b(?:personal injury|motor vehicle accident|auto accident|slip.and.fall|negligence action|individual employment discrimination)\b",re.I)
DISPOSITION=re.compile(r"\b(?:affirm\w*|revers\w*|vacat\w*|remand\w*|dismiss\w*|denied|granted|judgment|opinion|ordered|hold\w*)\b",re.I)
DC_DOC=re.compile(r"^/(opinions|judgments)/docs/(\d{4})/(\d{1,2})/(\d{2}-\d+)-(\d+)\.pdf$")
GPO_PACKAGE=re.compile(r"^USCOURTS-(ca(?:DC|[1-9]|1[013]))-[0-9]{2}-[0-9]+$",re.I)
MODS={"m":"http://www.loc.gov/mods/v3"}

def sources():
    return [(PREFIX+"dc-"+kind,DC+"/"+kind+"/bydate/thisweek",False) for kind in ("opinions","judgments")]+[(PREFIX+"govinfo-"+code,GPO+"/rss/uscourts-"+code+".xml",False) for code in CIRCUITS]

def normalize(v):
    v=re.sub(r"[^\w]+"," ",v.casefold()).strip()
    return re.sub(r"(?:\s+(?:llc|l l c|inc|incorporated|corp|corporation|ltd|limited|co|company|et al))+$","",v).strip()

def caption_matches(caption,cfg):
    # Match legal parties, not isolated mentions in a document. Corporate suffixes
    # are normalized, but don't match a surname inside an individual's full name.
    sides=re.split(r"\s+v\.?\s+|;|\s+and\s+",caption,flags=re.I)
    parties={normalize(x) for x in sides}
    for alias in sorted(cfg.get("companies",[]),key=len,reverse=True):
        if normalize(alias) in parties:
            return alias
    m=AGENCY.search(caption)
    return m.group(0) if m else None

def material(body):
    return bool(FREIGHT.search(body) and ISSUE.search(body) and DISPOSITION.search(body)
                and (not ROUTINE.search(body) or re.search(r"\b(?:preempt\w*|Carmack|broker liability|class action|antitrust|regulation\w*)\b",body,re.I)))

class PublicCourtRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        verify_pdf(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def verify_pdf(url):
    u=urlsplit(url)
    if u.scheme!="https" or u.netloc not in {"media.cadc.uscourts.gov","www.govinfo.gov"} or not u.path.endswith(".pdf") or u.query or u.fragment:
        raise ValueError("Not an approved public court PDF")
    require_allowed(url)

def pdf_text(url):
    from pypdf import PdfReader
    verify_pdf(url)
    with build_opener(PublicCourtRedirect()).open(Request(url,headers={"User-Agent":"Freight Tripwire public court document reader","Accept":"application/pdf"}),timeout=15) as r:
        verify_pdf(r.geturl())
        raw=r.read(MAX_PDF+1)
    if len(raw)>MAX_PDF or not raw.startswith(b"%PDF"):
        raise ValueError("Court PDF too large or invalid")
    reader=PdfReader(BytesIO(raw))
    result=" ".join((p.extract_text() or "") for p in reader.pages[:12])
    if len(result.strip())<100:
        raise ValueError("Court PDF text unavailable")
    return re.sub(r"\s+"," ",result).strip()[:80000]

def date_probe(value):
    try:return datetime.strptime(value,"%Y-%m-%d").date()
    except (TypeError,ValueError):
        try:return parsedate_to_datetime(value) if isinstance(value,str) else None
        except (TypeError,ValueError,OverflowError):return None

def make_entry(caption,link,source,day,doc_id,company=None,body="",published=None):
    return {"title":caption,"link":link,"source":source,"published":published or day,
            "court_file_date":day,"court_material":bool(company and material(body)),
            "court_company":company,"primary_item_id":"court:"+doc_id,
            "court_time_kind":"govinfo_package" if published else "date_only",
            "summary":("Filed "+day+". "+body[:900]) if company else "",
            "publication_time_basis":"GovInfo package posting time; court filing date separate" if published else "Court filing date; posting time not stated"}

def parse_dc(raw,kind,source):
    soup=BeautifulSoup(raw,"html.parser")
    if "U.S. Court of Appeals for the D.C. Circuit" not in soup.get_text(" ",strip=True):
        raise ValueError("D.C. Circuit list layout invalid")
    result=[]
    for anchor in soup.select("a[href]"):
        href=anchor["href"]; path=urlsplit(href).path
        m=DC_DOC.fullmatch(path)
        if not m:continue
        if m[1]!=kind or (urlsplit(href).netloc and urlsplit(href).netloc!="media.cadc.uscourts.gov"):
            raise ValueError("Unexpected D.C. court document link")
        card=anchor.find_parent("div",class_="pb-3")
        party=card.select_one(".col-sm-9 > .row") if card else None
        stamp=card.select_one(".small") if card else None
        if not party or not stamp:raise ValueError("Court row metadata incomplete")
        caption=party.get_text(" ",strip=True)
        day=datetime.strptime(stamp.get_text(strip=True),"%m/%d/%Y").date().isoformat()
        if not caption or not day.startswith(m[2]+"-"+m[3].zfill(2)):raise ValueError("Court row identity/date mismatch")
        result.append((caption,DC+path,day,"dc:"+m[4]+":"+m[5]))
    # Explicit empty list is allowed only if clearly marked by the court.
    if not result and not re.search(r"no (?:opinions|judgments)(?: were)? (?:found|issued|released|available)|no results",soup.get_text(" ",strip=True),re.I):
        raise ValueError("Court list empty without explicit no-results marker")
    return result

def collect_dc(fetch,kind,source,cfg,at=None,read_pdf=pdf_text):
    today=(at or datetime.now(ET_ZONE)).astimezone(ET_ZONE).date()
    cutoff=today-timedelta(days=1)
    months={today.strftime("%Y/%m"),cutoff.strftime("%Y/%m")}
    out=[]; count=0; ids=set()
    for month in sorted(months):
        raw=fetch(f"{DC}/{kind}/bydate/{month}",timeout=15,attempts=1)
        for caption,link,day,docid in parse_dc(raw,kind,source):
            if docid in ids:continue
            ids.add(docid)
            # Only recent documents are PDF-read; old items still establish dated listing health.
            company=caption_matches(caption,cfg) if cutoff.isoformat()<=day<=today.isoformat() else None
            body=""
            if company:
                count+=1
                if count>MAX_DOCS:raise ValueError("D.C. Circuit targeted document bound exceeded")
                body=read_pdf(link)
            out.append(make_entry(caption,link,source,day,docid,company,body))
    return out

def parse_gpo_packages(raw,code):
    root=ET.fromstring(raw)
    if root.tag!="rss":raise ValueError("GovInfo feed structure invalid")
    entries=[]
    for item in root.findall("./channel/item"):
        package=item.findtext("guid","").strip(); caption=item.findtext("title","").strip()
        date=item.findtext("pubDate","").strip()
        stamp=parsedate_to_datetime(date)
        link=item.findtext("link","").strip()
        if not GPO_PACKAGE.fullmatch(package) or package.split("-")[1].casefold()!=code or not stamp.tzinfo or not caption or link!=GPO+"/app/details/"+package+"/context":
            raise ValueError("GovInfo package metadata invalid")
        entries.append((package,caption,date,stamp,link))
    if not entries:raise ValueError("GovInfo unexpectedly empty")
    return entries

def collect_gpo(fetch,code,source,cfg,at=None,read_pdf=pdf_text):
    at=at or datetime.now(UTC)
    today=at.astimezone(ET_ZONE).date()
    cutoff=today-timedelta(days=1)
    out=[]; count=0
    packages=parse_gpo_packages(fetch(source,timeout=15,attempts=1),code)
    for package,title,pub,stamp,package_link in packages:
        caption=re.sub(r"^\d{2}-\d+\s+-\s+","",title)
        company=caption_matches(caption,cfg)
        if not company or not cutoff<=stamp.astimezone(ET_ZONE).date()<=today:
            # This is a package posting, not an opinion; count only as coverage evidence.
            out.append(make_entry(caption,package_link,source,stamp.date().isoformat(),"package:"+package))
            continue
        count+=1
        if count>MAX_DOCS:raise ValueError("GovInfo targeted package bound exceeded")
        mods=ET.fromstring(fetch(GPO+"/metadata/pkg/"+package+"/mods.xml",timeout=15,attempts=1))
        granules=mods.findall("m:relatedItem[@type='constituent']",MODS)
        if not granules:raise ValueError("GovInfo package has no constituent opinion metadata")
        for record in granules:
            day=record.findtext("m:originInfo/m:dateIssued",namespaces=MODS)
            if not day:raise ValueError("GovInfo granule filing date missing")
            filed=datetime.strptime(day,"%Y-%m-%d").date()
            if not cutoff<=filed<=today:continue
            gid=record.findtext("m:extension/m:accessId",namespaces=MODS)
            if not gid or not re.fullmatch(re.escape(package)+r"-\d+",gid):raise ValueError("GovInfo granule identity invalid")
            doc=record.findtext("m:extension/m:docketText",namespaces=MODS) or ""
            if code=="cadc":
                m=re.search(r"\[(\d{6,})\]",doc)
                if not m:raise ValueError("D.C. GovInfo granule lacks exact court document ID")
                bits=package.split("-");docid=f"dc:{bits[-2]}-{int(bits[-1])}:{m[1]}"
            else:docid=gid
            url=GPO+"/content/pkg/"+package+"/pdf/"+gid+".pdf"
            count+=1
            if count>MAX_DOCS:raise ValueError("GovInfo targeted document bound exceeded")
            body=read_pdf(url)
            # A package timestamp cannot identify individual older granules in a multi-document package.
            published=pub if len(granules)==1 else None
            out.append(make_entry(caption,url,source,day,docid,company,body,published))
    return out

def collect(source_id,source,fetch,cfg):
    if source_id.startswith(PREFIX+"dc-"):
        return collect_dc(fetch,source_id.removeprefix(PREFIX+"dc-"),source,cfg)
    code=source_id.removeprefix(PREFIX+"govinfo-")
    if code not in CIRCUITS:raise ValueError("Unknown court feed")
    return collect_gpo(fetch,code,source,cfg)

def label(item):
    if item.get("court_material") and item.get("court_company"):
        when="GovInfo posting; filing date separate" if item.get("court_time_kind")=="govinfo_package" else "newly observed; filing date only"
        return ("P2",item["court_company"],"PRIMARY SOURCE — federal court decision; "+when)
    return None

def freshness(item,max_age,at=None):
    if item.get("court_time_kind")!="date_only":return None
    at=at or datetime.now(UTC)
    try:
        previous=datetime.fromisoformat(item["court_observed_after"])
        observed=datetime.fromisoformat(item["court_observed_at"])
        filed=datetime.strptime(item["court_file_date"],"%Y-%m-%d").date()
        if not previous.tzinfo or not observed.tzinfo:return "unverified_publication_time"
    except (KeyError,ValueError,TypeError):return "unverified_publication_time"
    if filed!=observed.astimezone(ET_ZONE).date():return "stale"
    if not previous<=observed<=at or (at-previous).total_seconds()>max_age*60:return "unverified_publication_time"
    return "fresh"
