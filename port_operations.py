"""Daily operational signals from The Dwell; original port reports remain authoritative."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import json, re, math

SOURCES = {
    "rail": "https://the-dwell.com/api/v1/series/boxdwell/rail-dwell-la-long-beach.json",
    "imports": "https://the-dwell.com/api/v1/series/boxdwell/los-angeles-import-containers.json",
}
TZ = ZoneInfo("America/Los_Angeles")
MAX_REPORT_AGE = 5

def count(value):
    m = re.fullmatch(r"\s*([0-9][0-9,]*)(?:\s+boxes)?\s*", str(value))
    if not m:
        raise ValueError("Unrecognized container count")
    return int(m.group(1).replace(",", ""))

def pct(value):
    n = float(str(value).strip().removesuffix("%"))
    if not math.isfinite(n) or not 0 <= n <= 100:
        raise ValueError("Invalid percentage")
    return n

def add(out, day, name, total, aged):
    if not 0 <= aged <= total or total <= 0:
        raise ValueError("Invalid container counts for " + name)
    out.setdefault(day, {})[name] = {"waiting":total,"aged":aged,"share":100*aged/total}

def report_date(value):
    return datetime.strptime(value, "%b %d, %Y").date().isoformat()

def parse(kind, payload):
    d = json.loads(payload) if isinstance(payload, (str,bytes)) else payload
    if not d.get("source"):
        raise ValueError("Missing source attribution")
    through = date.fromisoformat(d["data_through"]).isoformat()
    out = {}
    if kind == "rail":
        for t in d["tables"]:
            caption = t.get("caption") or ""
            m = re.match(r"Last four weeks, Port of (Los Angeles|Long Beach):", caption)
            if m:
                port = m.group(1)
                if t["columns"][:4] != ["Report date","Waiting for rail","9+ days","9+ share"]:
                    raise ValueError("Rail history schema changed")
                for r in t["rows"]:
                    day = report_date(r[0])
                    add(out,day,port,count(r[1]),count(r[2]))
                    if abs(out[day][port]["share"]-pct(r[3]))>0.15:
                        raise ValueError("Rail share mismatch")
                    for i, rr in [(4,"BNSF"),(5,"Union Pacific")]:
                        if len(r)<=i: continue
                        match = re.fullmatch(r"([\d,]+)\s+\(([\d.]+)%\)",r[i])
                        if match:
                            out[day][port+" / "+rr]={"aged":count(match[1]),"share":pct(match[2])}
            m = re.match(r"By terminal, Port of (Los Angeles|Long Beach) \(report of ([^)]+)\)", caption)
            if m:
                day=report_date(m[2])
                if t["columns"][:4] != ["Terminal","Waiting for rail","9+ days","9+ share"]:
                    raise ValueError("Terminal schema changed")
                for r in t["rows"]:
                    if not r[0] or r[0].strip().lower() in ("total","all terminals"): continue
                    if str(r[1]).strip() in ("0","0 boxes") and str(r[2]).strip() in ("0","0 boxes"): continue
                    add(out,day,m[1]+" / terminal "+r[0],count(r[1]),count(r[2]))
    elif kind == "imports":
        for t in d["tables"]:
            if t.get("columns")==["Report date","Import boxes on terminal","5-8 days","9+ days","9+ share"]:
                for r in t["rows"]:
                    day=report_date(r[0])
                    add(out,day,"Los Angeles / all imports",count(r[1]),count(r[3]))
    else:
        raise ValueError("Unknown reader")
    # Daily series are share-only; weekly and current tables supply absolute counts.
    for s in d.get("series",[]):
        name=s.get("label")
        if kind=="rail" and name not in ("Los Angeles","Long Beach"): continue
        if kind=="imports" and name!="9+ day share": continue
        name=name if kind=="rail" else "Los Angeles / all imports"
        if s.get("unit")!="percent": raise ValueError("Unexpected series unit")
        for p in s["points"]:
            day=date.fromisoformat(p["date"]).isoformat()
            out.setdefault(day,{}).setdefault(name,{}).setdefault("share",pct(p["value"]))
    required={"Los Angeles","Long Beach"} if kind=="rail" else {"Los Angeles / all imports"}
    for name in required:
        if not any(name in v and "waiting" in v[name] for v in out.values()):
            raise ValueError("Missing counts for "+name)
    if any(day>through for day in out):
        raise ValueError("Observation newer than source data_through")
    return out, through, d["source"]

def signals(history, current_day, name):
    current=history[current_day][name]
    day=date.fromisoformat(current_day)
    results=[]
    for metric, days, threshold in [("waiting",1,15),("waiting",7,25),("aged",7,20),("share",7,5)]:
        # Allow comparison 6–10 days ago for weekly reports; never call it exactly 7 days.
        choices=[]
        for old, entities in history.items():
            delta=(day-date.fromisoformat(old)).days
            if (delta==1 if days==1 else 6<=delta<=10) and metric in entities.get(name,{}) and metric in current:
                choices.append((abs(delta-days),old,entities[name][metric]))
        if not choices: continue
        _, old, before=min(choices)
        after=current[metric]
        if metric!="share" and before<100: continue
        change=after-before if metric=="share" else 100*(after-before)/before
        if abs(change)>=threshold:
            results.append(f"{metric}: {before:,.1f} → {after:,.1f} ({change:+.1f}{' percentage points' if metric=='share' else '%'}) vs {old}")
    return results

def run(state, fetch, publish, log, dry_run=False, at=None):
    now=at or datetime.now(TZ)
    today=now.astimezone(TZ).date()
    root=state.setdefault("port_operations",{})
    for kind,url in SOURCES.items():
        h=root.setdefault(kind,{"history":{},"alerted":{}})
        if h.get("last_attempt_day")==today.isoformat(): continue
        # Retry temporary failures on a later scan, at most once per hour.
        if h.get("retry_after",0)>now.timestamp(): continue
        try:
            observations, through, source=parse(kind,fetch(url,timeout=15,attempts=1))
            if not 0<=(today-date.fromisoformat(through)).days<=MAX_REPORT_AGE:
                raise ValueError("Source data stale or future-dated: "+through)
            hist=h["history"]
            initial=not h.get("last_success")
            for day,entities in observations.items():
                for name,metrics in entities.items():
                    hist.setdefault(day,{}).setdefault(name,{}).update(metrics)
            h["history"]=hist={d:v for d,v in hist.items() if d>=(today-timedelta(days=120)).isoformat()}
            if not initial:
                latest={}
                for day,entities in sorted(observations.items()):
                    for name in entities: latest[name]=day
                # One bundled alert per reader per report; include only new observation dates.
                lines=[]; keys=[]
                for name,day in sorted(latest.items()):
                    if (today-date.fromisoformat(day)).days>MAX_REPORT_AGE: continue
                    key=name+"|"+day
                    if key in h["alerted"]: continue
                    changes=signals(hist,day,name)
                    if changes:
                        lines.append(name+" ("+day+"): "+ "; ".join(changes))
                        keys.append(key)
                if lines:
                    title="DATA ALERT | "+("LA/LB rail dwell" if kind=="rail" else "LA import dwell")
                    message="Operational change, not a confirmed cause. Source: "+source+" via The Dwell.\n"+"\n".join(lines)
                    if not dry_run:
                        publish(title,message,url,priority=3)
                        log({"title":title,"source":url,"link":url,"published":through,"summary":message},("DATA","Port operations","The Dwell; verify original port reports"))
                    for key in keys: h["alerted"][key]=today.isoformat()
            else:
                # Historical observations are a baseline, not breaking news.
                for day,entities in observations.items():
                    for name in entities: h["alerted"][name+"|"+day]=today.isoformat()
            h["alerted"]={k:v for k,v in h["alerted"].items() if v>=(today-timedelta(days=120)).isoformat()}
            h.update(last_attempt_day=today.isoformat(),last_success=now.isoformat(),data_through=through,error="",retry_after=0)
        except Exception as exc:
            h.update(error=str(exc)[:260],retry_after=now.timestamp()+3600)
    return {k:{x:v for x,v in h.items() if x not in ("history","alerted")} for k,h in root.items()}
