"""Bounded public federal appellate judgments/opinions pilot.
Court filing dates are not timestamps; GovInfo timestamps describe package posting,
not case filing. Only targeted party/agency captions get document-level review.
"""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from io import BytesIO
from urllib.parse import urljoin, urlsplit, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler, HTTPCookieProcessor
from http.cookiejar import CookieJar
from zoneinfo import ZoneInfo
import re
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from publisher_policy import require_allowed

ET_ZONE=ZoneInfo("America/New_York")
UTC=timezone.utc
DC="https://media.cadc.uscourts.gov"
GPO="https://www.govinfo.gov"
OHIO="https://www.supremecourt.ohio.gov/rod/docs/?source=12"
OHIO_HOST="www.supremecourt.ohio.gov"
OHIO_PDF=re.compile(r"^/rod/docs/pdf/12/(\d{4})/(\d{4}-Ohio-\d+)\.pdf$")
PREFIX="official:court:"
CIRCUITS=("cadc","ca1","ca2","ca3","ca4","ca5","ca6","ca7","ca8","ca9","ca10","ca11","ca13")
DISTRICTS=("caed","nmd")
MAX_DOCS=8
MAX_PDF=3_000_000
AGENCY=re.compile(r"\b(?:FMCSA|Federal Motor Carrier Safety Administration|STB|Surface Transportation Board|FMC|Federal Maritime Commission|Federal Railroad Administration|National Transportation Safety Board)\b",re.I)
FREIGHT=re.compile(r"\b(?:freight|trucking|motor carriers?|railroads?|intermodal|rail carriers?|cargo|shipping act|ocean carriers?|freight brokers?|brokerage|drayage|transportation of (?:goods|property)|49\s*(?:C\.?F\.?R\.?|U\.?S\.?C\.?))\b",re.I)
ISSUE=re.compile(r"\b(?:broker transparency|transaction records|broker(?:age)? compensation|broker.carrier agreement|regulatory waiver|49\s*C\.?F\.?R\.?\s*§?\s*371\.3|cargo (?:theft|fraud|liabilit\w*|loss)|Carmack|freight (?:fraud|broker\w*|rates?|charges?)|shipping act|demurrage|detention charges?|interchange|trackage rights|rail rate|merger|antitrust|price.fix\w*|bankrupt\w*|chapter 11|operating authorit\w*|safety regulation\w*|rulemaking|administrative procedure act|preempt\w*|misclassif\w*|independent contractor|class action|collective bargaining|injunction|arbitration agreement|broker liability|insurance coverage|false claims|contractual waiver)\b",re.I)
ROUTINE=re.compile(r"\b(?:personal injury|motor vehicle accident|auto accident|slip.and.fall|negligence action|individual employment discrimination)\b",re.I)
DISPOSITION=re.compile(r"\b(?:affirm\w*|revers\w*|vacat\w*|remand\w*|dismiss\w*|denied|granted|judgment|opinion|ordered|hold\w*)\b",re.I)
DC_DOC=re.compile(r"^/(opinions|judgments)/docs/(\d{4})/(\d{1,2})/(\d{2}-\d+)-(\d+)\.pdf$")
GPO_PACKAGE=re.compile(r"^USCOURTS-(?:ca(?:DC|[1-9]|1[013])-[0-9]{2}-[0-9]+|(?:caed|nmd)-[0-9]+_[0-9]{2}-(?:cv|cr|mc|mj|po)-[0-9]+)$",re.I)
MODS={"m":"http://www.loc.gov/mods/v3"}

def ohio_source():
    return (PREFIX+"ohio-12",OHIO,False)

def sources():
    return [(PREFIX+"dc-"+kind,DC+"/"+kind+"/bydate/thisweek",False) for kind in ("opinions","judgments")]+[(PREFIX+"govinfo-"+code,GPO+"/rss/uscourts-"+code+".xml",False) for code in CIRCUITS+DISTRICTS]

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
    if u.scheme!="https" or u.netloc not in {"media.cadc.uscourts.gov","www.govinfo.gov",OHIO_HOST} or not u.path.endswith(".pdf") or u.query or u.fragment:
        raise ValueError("Not an approved public court PDF")
    if u.netloc==OHIO_HOST and not OHIO_PDF.fullmatch(u.path):
        raise ValueError("Not an Ohio Twelfth District opinion PDF")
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
        if not company and code in DISTRICTS:
            # Exact corporate caption context, not arbitrary substrings in names
            # or all personal injury dockets; document-level materiality still applies.
            for party in re.split(r"\s+v\.?\s+",caption,flags=re.I):
                if re.search(r"\b(?:trucking|freight|logistics|transportation)\b",party,re.I) and re.search(r"\b(?:Inc\.?|LLC|Corp\.?|Ltd\.?)\b",party,re.I):
                    company=party.strip()[:120]; break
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

class OhioRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if urlsplit(newurl).scheme!="https" or urlsplit(newurl).netloc!=OHIO_HOST or urlsplit(newurl).path!="/rod/docs/":
            raise ValueError("Unexpected Ohio opinions redirect")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def ohio_list(today):
    """One public GET and one read-only search submission; retain session cookies.
    Default list is five rows, so cannot be treated as complete."""
    opener=build_opener(HTTPCookieProcessor(CookieJar()),OhioRedirect())
    headers={"User-Agent":"Freight Tripwire public appellate opinions reader","Accept":"text/html"}
    def request(data=None):
        hdr={**headers,"Content-Type":"application/x-www-form-urlencoded","Referer":OHIO} if data else headers
        with opener.open(Request(OHIO,data=data,headers=hdr),timeout=15) as response:
            u=urlsplit(response.geturl())
            if u.scheme!="https" or u.netloc!=OHIO_HOST or u.path!="/rod/docs/":
                raise ValueError("Unexpected Ohio opinions response")
            raw=response.read(1_500_001)
            if len(raw)>1_500_000:raise ValueError("Ohio opinions response too large")
            return raw
    initial=BeautifulSoup(request(),"html.parser")
    form=initial.find("form")
    if not form or urljoin(OHIO,form.get("action",""))!=OHIO:
        raise ValueError("Ohio opinion search form changed")
    fields={x["name"]:x.get("value","") for x in form.find_all("input")
            if x.get("name") and x.get("type") in ("hidden","text")}
    for select in form.find_all("select"):
        if not select.get("name"):continue
        option=select.select_one("option[selected]") or select.select_one("option")
        if option is None:raise ValueError("Ohio search option missing")
        fields[select["name"]]=option["value"]
    prefix="ctl00$MainContent$"
    if fields.get(prefix+"ddlCourt")!="12" or not fields.get("__VIEWSTATE"):
        raise ValueError("Ohio search did not select Twelfth District")
    cutoff=today-timedelta(days=1)
    fields.update({prefix+"ddlDecidedYearMin":str(cutoff.year),
                   prefix+"ddlDecidedYearMax":str(today.year),
                   prefix+"ddlRowsPerPage":"50",prefix+"btnSubmit":"Submit",
                   "__EVENTTARGET":"","__EVENTARGUMENT":""})
    return request(urlencode(fields).encode())

def parse_ohio(raw,cfg,at=None,read_pdf=pdf_text):
    today=(at or datetime.now(ET_ZONE)).astimezone(ET_ZONE).date()
    cutoff=today-timedelta(days=1)
    soup=BeautifulSoup(raw,"html.parser")
    def selected(id):
        option=soup.select_one("#"+id+" option[selected]")
        return option.get("value") if option else None
    if selected("MainContent_ddlCourt")!="12" or selected("MainContent_ddlRowsPerPage")!="50" or selected("MainContent_ddlDecidedYearMin")!=str(cutoff.year) or selected("MainContent_ddlDecidedYearMax")!=str(today.year):
        raise ValueError("Ohio search scope/row count not verified")
    total=re.search(r"This search returned ([\d,]+) rows",soup.get_text(" ",strip=True))
    if not total:raise ValueError("Ohio search row count missing")
    n=int(total[1].replace(",",""))
    table=soup.find("table",id="MainContent_gvResults")
    if n==0 and not table:return []
    if not table:raise ValueError("Ohio search result table missing")
    result=[]; count=0; posted_days=[]; ids=set()
    for row in table.find_all("tr"):
        cells=row.find_all("td",recursive=False)
        if len(cells)!=8:continue
        caption=cells[0].get_text(" ",strip=True)
        a=cells[0].find("a",href=True)
        summary=cells[2].get_text(" ",strip=True)
        filed=datetime.strptime(cells[5].get_text(strip=True),"%m/%d/%Y").date()
        posted=datetime.strptime(cells[6].get_text(strip=True),"%m/%d/%Y").date()
        code=cells[7].get_text(strip=True)
        url=urljoin(OHIO,a["href"]) if a else ""
        u=urlsplit(url); match=OHIO_PDF.fullmatch(u.path)
        if not caption or not match or u.netloc!=OHIO_HOST or u.scheme!="https" or match[2]!=code or match[1]!=str(filed.year) or posted<filed:
            raise ValueError("Ohio opinion identity or date mismatch")
        if code in ids:raise ValueError("Duplicate Ohio opinion WebCite")
        ids.add(code); posted_days.append(posted)
        company=caption_matches(caption,cfg) if cutoff<=posted<=today else None
        body=""
        if company:
            count+=1
            if count>MAX_DOCS:raise ValueError("Ohio targeted document bound exceeded")
            body=read_pdf(url)
        entry=make_entry(caption,url,OHIO,filed.isoformat(),"ohio:"+code,company,body)
        entry.update(published=posted.isoformat(),court_posted_date=posted.isoformat(),
                     publication_time_basis="Ohio opinion index posted date; exact time unknown; decision date separate")
        if entry["court_material"]:
            entry["summary"]="Decided "+filed.isoformat()+"; posted "+posted.isoformat()+". "+summary[:850]
        result.append(entry)
    if len(result)!=min(n,50):
        raise ValueError("Ohio listing row count mismatch")
    if any(a<b for a,b in zip(posted_days,posted_days[1:])):
        raise ValueError("Ohio listing no longer ordered by posting date")
    if n>len(result) and (not posted_days or posted_days[-1]>=cutoff):
        raise ValueError("Ohio 50-row bound does not cover recent posting window")
    return result

def collect_ohio(cfg,at=None,read_pdf=pdf_text):
    at=at or datetime.now(UTC)
    return parse_ohio(ohio_list(at.astimezone(ET_ZONE).date()),cfg,at,read_pdf)

def collect(source_id,source,fetch,cfg):
    import court_filings
    import texas_case
    if source_id==texas_case.SOURCE_ID and source==texas_case.URL:
        return texas_case.collect(fetch)
    if source_id.startswith(court_filings.PREFIX):
        return court_filings.collect(source_id,source,fetch,cfg)
    if source_id==PREFIX+"ohio-12":
        return collect_ohio(cfg)
    if source_id.startswith(PREFIX+"dc-"):
        return collect_dc(fetch,source_id.removeprefix(PREFIX+"dc-"),source,cfg)
    code=source_id.removeprefix(PREFIX+"govinfo-")
    if code not in CIRCUITS+DISTRICTS:raise ValueError("Unknown court feed")
    return collect_gpo(fetch,code,source,cfg)

def label(item):
    if item.get("court_case_watch") == "26-0803" and item.get("court_material"):
        return ("P2", "Highway App", "PRIMARY SOURCE — Texas Supreme Court docket 26-0803; newly observed event, docket date only; not a finding on the merits")
    if item.get("court_filing_kind") and item.get("court_material") and item.get("court_company"):
        return ("TIP",item["court_company"], "New civil complaint lead — "+("official court RSS" if item["court_filing_kind"]=="native" else "CourtListener/RECAP document-date search")+"; claim details unverified")
    if item.get("court_material") and item.get("court_company"):
        when="GovInfo posting; filing date separate" if item.get("court_time_kind")=="govinfo_package" else "newly observed; filing date only"
        return ("P2",item["court_company"],"PRIMARY SOURCE — "+("Ohio appellate court decision; " if item.get("court_posted_date") else "federal court decision; ")+("newly observed; posted date only" if item.get("court_posted_date") else when))
    return None

def freshness(item,max_age,at=None):
    if item.get("court_time_kind")=="texas_case":
        import texas_case
        return texas_case.freshness(item,max_age,at)
    if item.get("court_time_kind")!="date_only":return None
    at=at or datetime.now(UTC)
    try:
        previous=datetime.fromisoformat(item["court_observed_after"])
        observed=datetime.fromisoformat(item["court_observed_at"])
        filed=datetime.strptime(item.get("court_posted_date") or item["court_file_date"],"%Y-%m-%d").date()
        if not previous.tzinfo or not observed.tzinfo:return "unverified_publication_time"
    except (KeyError,ValueError,TypeError):return "unverified_publication_time"
    if filed!=observed.astimezone(ET_ZONE).date():return "stale"
    if not previous<=observed<=at or (at-previous).total_seconds()>max_age*60:return "unverified_publication_time"
    return "fresh"
