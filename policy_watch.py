"""Bounded public policy sources: federal bill versions/status, Maryland legislation,
Federal Register deadline calendar, optional Regulations.gov GET reader.
No paid services, comment submissions, or assumed publication dates.
"""
from datetime import datetime, date, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import csv
import hashlib
import io
import json
import os
import re
import xml.etree.ElementTree as XML
from zoneinfo import ZoneInfo
import federal_register as fr

UTC=timezone.utc
ET=ZoneInfo("America/New_York")
PREFIX="official:policy:"
BILLS="https://www.govinfo.gov/rss/bills.xml"
ENROLLED="https://www.govinfo.gov/rss/bills-enr.xml"
LAWS="https://www.govinfo.gov/rss/plaw.xml"
GPO="https://www.govinfo.gov"
MD="https://mgaleg.maryland.gov"
REG_API="https://api.regulations.gov/v4/documents"
REG_PUBLIC="https://www.regulations.gov"
AGENCIES=("federal-motor-carrier-safety-administration","federal-railroad-administration","surface-transportation-board","federal-maritime-commission","federal-highway-administration","pipeline-and-hazardous-materials-safety-administration","environmental-protection-agency","labor-department","wage-and-hour-division","national-highway-traffic-safety-administration","industry-and-security-bureau","u-s-customs-and-border-protection")
TERM=re.compile(r"\b(?:freight|truck(?:s|ing|load| drivers?| trailers?)?|motor carriers?|commercial motor vehicles?|commercial driver(?:s|['’]s)? licen[cs]es?|CDL|trailer(?:s)?|semi[- ]trailers?|railroad(?:s)?|intermodal|cargo|container shipping|port (?:infrastructure|security|congestion)|surface transportation|broker transparency|freight brokers?|double.broker|connected vehicle security|hazardous materials transportation|joint employer|heavy.duty (?:engines?|vehicles?|trucks?)|tolls?|road (?:weight|restrictions?)|trucking insurance|Dalilah.s Law|REVOKE Act)\b",re.I)
LOW=re.compile(r"\b(?:school buses?|passenger rail|telecommunications carrier|honoring|commemorat\w*|designat\w* (?:the )?(?:facility|post office)|postal service facility|passenger vehicles?|airspace|motorcycle|driver.s license (?:renewal|design))\b",re.I)
BILL_ID=re.compile(r"^BILLS-(\d{3})(hr|s|hjres|sjres|hconres|sconres|hres|sres)(\d+)([a-z][a-z0-9]*)$",re.I)
LAW_ID=re.compile(r"^PLAW-(\d{3})publ(\d+)$",re.I)
WATCHED=("119hr8730","119hr5688","119hr10237")
MAX_TRACKED=30
SHIPPER_EXCLUDE=re.compile(r"\b(?:qualification of drivers|implantable cardioverter|epilepsy|seizure disorders?|military service members|hearing exemption|vision exemption|diabetes exemption|mirror.camera exemption|individual driver|in the matter of .*?(?:operating authority registration|registration appeal)|rejecting application for operating authority|commemorat\w*|local checkpoint|paperwork review|motorcycle|school bus|passenger rail|amtrak|massachusetts bay transportation authority|airworthiness|airspace)\b",re.I)
SHIPPER_DIRECT=re.compile(r"\b(?:freight|truckload|less.than.truckload|intermodal|railroad|cargo|truck(?:s|ing| drivers?| trailers?| parking| length| weight| access| transportation)?|motor carriers?|commercial motor vehicles?|commercial driver(?:s|['’]s)? licen[cs]es?|CDL|joint employer|connected vehicle security|heavy.duty|hazardous materials|tolls?|road (?:weight|restrictions?)|drayage|container shipping|broker(?:age)?|rail crews?|rail line|demurrage|detention|Dalilah.s Law|REVOKE Act)\b",re.I)

def shipper_material(title,detail=""):
    if re.search(r"\bjoint.employer\b",title,re.I):return False  # conditional contract issue; retain in calendar without general-priority alert
    return bool(SHIPPER_DIRECT.search(title+" "+detail) and not SHIPPER_EXCLUDE.search(title) and not LOW.search(title))


def norm(s):
    return " ".join(unescape(s or "").split())

def today(at=None):
    return (at or datetime.now(UTC)).astimezone(ET).date()

def congresses(day):
    c=(day.year-1789)//2+1
    # Jan. 1–2 of an odd year are the closing Congress. Retain the prior
    # Congress during the transition for actual late-posted laws.
    if day.year%2 and day.month==1 and day.day<3:c-=1
    return {c,c-1} if day.month<=2 else {c}

def md_url(year):
    return MD+f"/{year}rs/misc/billsmasterlist/BillMasterList.csv"

def sources(cfg):
    result=[(PREFIX+"federal-bills",BILLS,False),(PREFIX+"federal-laws",LAWS,False),
            (PREFIX+"md-bills",md_url(today().year),False),
            (PREFIX+"fr-calendar",fr.ISSUE,False)]
    if cfg.get("regulations_gov_watch") and os.environ.get("REGULATIONS_GOV_API_KEY","").strip() not in {"","DEMO_KEY"}:
        result.append((PREFIX+"regulations-fmcsa",REG_PUBLIC+"/",False))
    return result

def bill_key(c,kind,n):
    return str(c)+kind.lower()+str(int(n))

def bill_status_url(key):
    m=re.fullmatch(r"(\d{3})(hr|s|hjres|sjres|hconres|sconres|hres|sres)(\d+)",key)
    if not m:raise ValueError("Invalid federal bill identity")
    return GPO+f"/bulkdata/BILLSTATUS/{m[1]}/{m[2]}/BILLSTATUS-{key}.xml"

def rss(raw,kind):
    root=XML.fromstring(raw)
    if root.tag!="rss":raise ValueError("GovInfo RSS malformed")
    out=[]
    for item in root.findall("./channel/item"):
        guid=norm(item.findtext("guid")); title=norm(item.findtext("title"))
        stamp=parsedate_to_datetime(item.findtext("pubDate",""))
        link=item.findtext("link","").strip()
        match=(BILL_ID if kind=="bill" else LAW_ID).fullmatch(guid)
        # Public-and-private-law feed includes private laws, which are excluded
        # rather than misrepresented as public statutes.
        if kind=="law" and re.fullmatch(r"PLAW-\d{3}pvt\d+",guid,re.I):continue
        if not match or not title or not stamp.tzinfo or link!=GPO+"/app/details/"+guid:
            raise ValueError("GovInfo bill/law item metadata mismatch")
        out.append((guid,match,title,stamp,link))
    if not out:raise ValueError("GovInfo policy feed unexpectedly empty")
    return out

def identity(key,*parts):
    return "policy:"+key+":"+hashlib.sha256("|".join(str(x) for x in parts).encode()).hexdigest()[:24]

def bill_record(key,raw,source,at=None):
    match=re.fullmatch(r"(\d{3})(hr|s|hjres|sjres|hconres|sconres|hres|sres)(\d+)",key)
    if not match:raise ValueError("Bill key invalid")
    b=XML.fromstring(raw).find("bill")
    if b is None or (b.findtext("congress"),(b.findtext("type") or "").lower(),b.findtext("number"))!=match.groups():
        raise ValueError("Bill status XML identity mismatch")
    action=b.find("latestAction")
    when=date.fromisoformat(action.findtext("actionDate")) if action is not None else None
    title=norm(b.findtext("title")); detail=norm(action.findtext("text")) if action is not None else ""
    if not title or not detail or not when or when>today(at):raise ValueError("Bill status latest action invalid")
    # Legal status is the actual latestAction on the official source, not RSS
    # package upload date. A stale status may lag other official announcements.
    link=b.findtext("legislationUrl") or bill_status_url(key)
    if urlsplit(link).scheme!="https" or urlsplit(link).hostname not in {"www.congress.gov","congress.gov","www.govinfo.gov"}:
        link=bill_status_url(key)
    return {"title":f"Congress {match[1]} {match[2].upper()} {match[3]}: {title}",
            "summary":f"Official bill status as of {when.isoformat()}: {detail.rstrip('.')}. Check later official signing or law publication separately.",
            "link":link,"source":source,"published":when.isoformat(),"policy_date":when.isoformat(),
            "policy_kind":"bill_status","policy_entity":key,"policy_material":True,
            "policy_status":detail,"policy_primary_url":bill_status_url(key),
            "primary_item_id":identity(key,when,detail),"publication_time_basis":"Congressional latest action date; posting time unknown"}

def collect_bills(fetch,prior=(),at=None):
    d=today(at)
    rows=rss(fetch(BILLS,timeout=12,attempts=1),"bill")+rss(fetch(ENROLLED,timeout=12,attempts=1),"bill")
    records=[]; tracked=set(WATCHED)|{k for k in prior if re.fullmatch(r"\d{3}(?:hr|s|hjres|sjres)\d+",k)}
    for guid,m,title,stamp,link in rows:
        k=bill_key(m[1],m[2],m[3])
        if int(m[1]) in congresses(d) and m[2].lower() in {"hr","s","hjres","sjres"} and TERM.search(title) and not LOW.search(title):
            tracked.add(k)
        records.append({"title":title,"link":link,"source":BILLS,"published":stamp.isoformat(),"policy_material":False,
                        "policy_kind":"bill_package","policy_entity":k,"primary_item_id":"policy:package:"+guid})
    # Track exact bill histories even when a text version falls off the 100-item
    # feed. Keep the bounded candidate roster visible and retain scope limitations.
    selected=list(WATCHED)+sorted(tracked-set(WATCHED),reverse=True)
    for k in selected[MAX_TRACKED:]:
        records.append({"title":"Status review deferred: "+k,"link":bill_status_url(k),"source":BILLS,"published":d.isoformat(),"policy_kind":"bill_candidate_deferred","policy_entity":k,"policy_material":False,"primary_item_id":"policy:deferred:"+k})
    for k in selected[:MAX_TRACKED]:
        records.append(bill_record(k,fetch(bill_status_url(k),timeout=12,attempts=1),BILLS,at))
    return records

def collect_laws(fetch,at=None):
    records=[]
    for guid,m,title,stamp,link in rss(fetch(LAWS,timeout=12,attempts=1),"law"):
        item={"title":title,"link":link,"source":LAWS,"published":stamp.isoformat(),"policy_kind":"law_package","policy_material":False,"primary_item_id":"policy:package:"+guid}
        if int(m[1]) in congresses(today(at)) and TERM.search(title) and not LOW.search(title):
            root=XML.fromstring(fetch(GPO+"/metadata/pkg/"+guid+"/mods.xml",timeout=12,attempts=1))
            ns={"m":"http://www.loc.gov/mods/v3"}
            issued=root.findtext("m:originInfo/m:dateIssued",namespaces=ns)
            dt=date.fromisoformat(issued)
            if dt>today(at):raise ValueError("Future GovInfo law date")
            item.update(policy_kind="public_law",policy_entity=guid,policy_date=dt.isoformat(),
                        published=dt.isoformat(),policy_material=True,summary=f"Published public law; source issue date {dt}. Review controlling text.",link=GPO+"/content/pkg/"+guid+"/pdf/"+guid+".pdf",primary_item_id=identity(guid,dt))
        records.append(item)
    return records

def parse_md(raw,year):
    reader=csv.DictReader(io.StringIO(raw.lstrip("\ufeff")))
    required={"Bill Number","Title","Synopsis","Current Status","Chapter No. (nnnn)","First Reading Date - House of Origin","year_session"," status current as of"}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):raise ValueError("Maryland legislative CSV schema mismatch")
    out=[]
    for r in reader:
        bill=r["Bill Number"]
        if not re.fullmatch(r"(?:HB|SB|HJ|SJ)\d{4}",bill or ""):
            # Administrative or resolution records use other codes; not bills.
            continue
        if str(year)+" Regular Session"!=r["year_session"]:raise ValueError("Maryland session mismatch")
        title=norm(r["Title"]); synopsis=norm(r["Synopsis"])
        if not TERM.search(title+" "+synopsis) or LOW.search(title):continue
        status=norm(r["Current Status"]);chapter=norm(r["Chapter No. (nnnn)"])
        if not status:continue
        asof=r[" status current as of"].strip()
        dt=datetime.strptime(asof.split()[0],"%m/%d/%Y").date()
        url=MD+"/mgawebsite/Legislation/Details/"+bill+f"?ys={year}RS"
        key=f"MD:{year}:{bill}"
        out.append({"title":f"Maryland {bill}: {title}","source":md_url(year),"link":url,
                    "summary":f"Official status: {status}. {synopsis}"[:1000],"published":dt.isoformat(),
                    "policy_date":dt.isoformat(),"policy_entity":key,"policy_kind":"state_bill",
                    "policy_status":status,"policy_material":shipper_material(title,synopsis),"policy_chapter":chapter,
                    "primary_item_id":identity(key,status,chapter),
                    "publication_time_basis":"Maryland snapshot as-of date, not the actual action date"})
    return out

def calendar_url(at=None):
    day=today(at)
    fields=("title","type","abstract","document_number","publication_date","html_url","pdf_url","agencies","comments_close_on","effective_on","docket_ids","regulation_id_numbers","dates")
    return fr.ISSUE+"?"+urlencode([("conditions[publication_date][gte]",(day-timedelta(days=92)).isoformat()),
        ("conditions[publication_date][lte]",day.isoformat()),("per_page",1000)]+
        [("conditions[agencies][]",a) for a in AGENCIES]+[("fields[]",f) for f in fields])

def parse_calendar(raw,at=None):
    day=today(at);end=day+timedelta(days=60);results=fr.results(raw);events={}
    for r in results:
        title=norm(r.get("title"));text=norm(r.get("abstract"));number=r.get("document_number","");kind=r.get("type","")
        if not re.fullmatch(r"(?:C\d+-)?\d{4}-\d{5}",number) or not title:raise ValueError("Federal Register calendar record identity invalid")
        if not (fr.classify(title,text,kind,[a.get("slug") for a in r.get("agencies",[])]) or
                (TERM.search(title+" "+text) and kind in {"Rule","Proposed Rule","Notice"} and not fr.ROUTINE.search(title))):continue
        dockets=sorted(norm(x) for x in r.get("docket_ids") or [] if norm(x))
        p=urlsplit(r.get("html_url",""))
        if p.scheme!="https" or p.netloc!="www.federalregister.gov" or number not in p.path:raise ValueError("Calendar original URL invalid")
        for field,event in (("comments_close_on","comment deadline"),("effective_on","effective date")):
            if not r.get(field):continue
            dt=date.fromisoformat(r[field])
            if not day<=dt<=end:continue
            # Exact same docket/date/type collapses; differing dates remain visible
            # for review, not assumed to supersede or amend one another.
            key=(tuple(dockets) if dockets else (number,),event,dt.isoformat())
            if key in events:
                if number not in events[key]["policy_documents"]:events[key]["policy_documents"].append(number)
                continue
            events[key]={"title":title,"link":r["html_url"],"source":fr.ISSUE,"published":r["publication_date"],
                "policy_kind":"calendar","policy_material":False,"policy_shipper_relevant":shipper_material(title,text),"policy_event":event,
                "policy_date":dt.isoformat(),"policy_entity":"; ".join(dockets) or number,"policy_documents":[number],
                "policy_dates_text":norm(r.get("dates"))[:700],"primary_item_id":identity("fr-calendar",key)}
    return sorted(events.values(),key=lambda x:(x["policy_date"],x["title"]))

def regulations_url(at=None):
    day=today(at)
    return REG_API+"?"+urlencode({"filter[agencyId]":"FMCSA","filter[postedDate][ge]":(day-timedelta(days=7)).isoformat(),"sort":"-postedDate","page[size]":250})

def parse_regulations(raw):
    data=json.loads(raw)
    rows=data.get("data");meta=data.get("meta") or {}
    if not isinstance(rows,list) or not isinstance(meta.get("totalElements"),int) or len(rows)!=meta["totalElements"]:
        raise ValueError("Regulations.gov response partial or malformed")
    out=[]
    for row in rows:
        a=row.get("attributes") or {};ident=row.get("id","");docket=a.get("docketId","")
        if row.get("type")!="documents" or a.get("agencyId")!="FMCSA" or not re.fullmatch(r"FMCSA-\d{4}-\d+-\d+",ident) or not ident.startswith(docket+"-"):
            raise ValueError("Unexpected FMCSA docket/document identity")
        stamp=datetime.fromisoformat(a["postedDate"].replace("Z","+00:00"))
        if not stamp.tzinfo:raise ValueError("Docket posted date missing")
        title=norm(a.get("title"))
        out.append({"title":title,"link":REG_PUBLIC+"/document/"+ident,"source":REG_PUBLIC+"/",
                    "published":stamp.date().isoformat(),"policy_date":stamp.date().isoformat(),
                    "policy_kind":"regulatory_document","policy_entity":docket,"policy_document_id":ident,
                    "policy_material":bool(title and shipper_material(title) and not fr.ROUTINE.search(title)),
                    "policy_status":a.get("documentType"),"policy_comment_end":a.get("commentEndDate"),
                    "policy_withdrawn":bool(a.get("withdrawn")),"policy_fr_number":a.get("frDocNum"),
                    "summary":f"FMCSA docket {docket}; {a.get('documentType')}; official document {ident}. Verify contents and disposition.",
                    "primary_item_id":identity(ident,a.get("withdrawn"),a.get("commentEndDate")),
                    "publication_time_basis":"Regulations.gov posted date; timestamp may represent date boundary"})
    return out

class NoRegRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Regulations.gov API unexpectedly redirected")

def reg_get(key,at=None):
    # Send registered GET credential only to the fixed official host, never in
    # a URL, public state, redirects or logs.
    req=Request(regulations_url(at),headers={"X-Api-Key":key,"Accept":"application/vnd.api+json","User-Agent":"Freight Tripwire public docket reader"})
    with build_opener(NoRegRedirect()).open(req,timeout=15) as resp:
        raw=resp.read(3_000_001)
    if len(raw)>3_000_000:raise ValueError("Regulations.gov document listing exceeded bound")
    return raw.decode("utf-8")

def collect(sid,source,fetch,previous=None,at=None):
    if sid==PREFIX+"federal-bills":return collect_bills(fetch,previous or (),at)
    if sid==PREFIX+"federal-laws":return collect_laws(fetch,at)
    if sid==PREFIX+"md-bills":return parse_md(fetch(source,timeout=12,attempts=1),today(at).year)
    if sid==PREFIX+"fr-calendar":return parse_calendar(fetch(calendar_url(at),timeout=15,attempts=1),at)
    if sid==PREFIX+"regulations-fmcsa":
        key=os.environ.get("REGULATIONS_GOV_API_KEY","").strip()
        if not key or key=="DEMO_KEY":raise ValueError("Registered Regulations.gov GET key required")
        return parse_regulations(reg_get(key,at))
    raise ValueError("Unknown policy source")

def label(item):
    if not item.get("policy_material"):return None
    return ("P2","Policy watch","PRIMARY SOURCE — "+item["policy_kind"].replace("_"," ")+"; shipper-impact review, not a confirmed cost or capacity effect")

def freshness(item,max_age,at=None):
    if not item.get("policy_kind"):return None
    at=at or datetime.now(UTC)
    try:
        previous=datetime.fromisoformat(item["policy_observed_after"])
        observed=datetime.fromisoformat(item["policy_observed_at"])
        when=date.fromisoformat(item["policy_date"])
        if not previous.tzinfo or not observed.tzinfo:return "unverified_publication_time"
    except (KeyError,ValueError,TypeError):return "unverified_publication_time"
    if not 0<=(today(observed)-when).days<=7:return "stale"
    if not previous<=observed<=at or (at-observed).total_seconds()>max_age*60:return "unverified_publication_time"
    return "fresh"
