"""EP724 weekly service signals. Intermodal first; carload is network context."""
import json, math
from datetime import datetime, date, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo
BASE="https://opendata.stb.gov/api/explore/v2.1/catalog/datasets/ep724-public-data"
LINK="https://opendata.stb.gov/explore/assets/ep724-public-data/"
DATE="report_period_end_date_analytics"
RAILS={"BNSF","CN","CSXT","NS","UP","CPKC"}
TZ=ZoneInfo("America/New_York")

def get(fetch, endpoint, **params):
    return json.loads(fetch(BASE+endpoint+"?"+urlencode(params),timeout=45,attempts=1))

def latest(fetch):
    return date.fromisoformat(get(fetch,"/records",select=DATE,order_by=DATE+" desc",limit=1)["results"][0][DATE][:10])

def week(fetch, day):
    where=f"{DATE} = date'{day.isoformat()}'"
    n=get(fetch,"/records",where=where,limit=1)["total_count"]
    rows=get(fetch,"/exports/json",where=where,limit=-1)
    if not isinstance(rows,list) or not n or len(rows)!=n:
        raise ValueError("Incomplete STB weekly export")
    return parse(rows,day)

def policy(measure, sub):
    im=sub.casefold() in ("intermodal","containers","trailers")
    if measure=="average_train_speed":
        return (im,5 if im else 10,1.0,"mph")
    if measure=="average_terminal_dwell_time":
        return (False,10 if sub.casefold()=="system" else 20,3,"hours")
    if measure.startswith("average_trains_holding_"):
        return (im,25,1,"trains/day")
    if measure in ("average_count_loaded_cars_not_moved_48hrs","average_count_empty_cars_not_moved_48hrs"):
        return (im,20,20,"railcars")
    if measure=="average_cars_on_line":
        return (im,10 if im else 20,100,"railcars")
    if measure in ("carloads_originated","carloads_received"):
        return (im,20,100,"carloads")
    return None

def parse(rows,day):
    out={}
    seen=set()
    for r in rows:
        if r[DATE][:10]!=day.isoformat(): raise ValueError("Mixed report periods")
        rail,m,s=(r[k] for k in ("railroad_mark","measure_name_analytics","sub_measure_analytics"))
        if rail not in RAILS or not isinstance(s,str) or not policy(m,s): continue
        key="|".join((rail,m,s))
        if key in seen: raise ValueError("Duplicate EP724 observation "+key)
        seen.add(key)
        v=r["fact_value_analytics"]
        if v is None: continue
        if isinstance(v,bool) or not isinstance(v,(float,int)) or not math.isfinite(v) or v<0: raise ValueError("Invalid EP724 value "+key)
        out[key]=v
    if any(rail+"|average_train_speed|Intermodal" not in out for rail in RAILS):
        raise ValueError("Missing critical intermodal speed series")
    return out

def analyze(history,day):
    current=history[day.isoformat()]
    prior=history.get((day-timedelta(days=7)).isoformat(),{})
    alerts={}
    for k,v in current.items():
        if k not in prior: continue
        rail,m,s=k.split("|")
        direct,threshold,floor,unit=policy(m,s)
        old=prior[k]; delta=v-old
        if abs(delta)<floor or (old>0 and abs(delta)/old*100<threshold): continue
        if old==0 and delta<=0: continue
        percent=f"{100*delta/old:+.1f}%" if old else "from zero"
        line=f"{s} / {m.removeprefix('average_').replace('_',' ')}: {old:,.1f} → {v:,.1f} {unit} ({percent})"
        # Other business lines can share crews, power and track, but are not proof of intermodal impact.
        if not direct:
            if m in ("carloads_originated","carloads_received","average_cars_on_line") and delta<0: continue
            if m=="average_train_speed" and delta>=0: continue
            if (m.startswith("average_trains_holding_") or "not_moved" in m or m=="average_terminal_dwell_time") and delta<=0: continue
        a=alerts.setdefault(rail,{"direct":[],"context":[]})
        a["direct" if direct else "context"].append((abs(delta)/max(old,floor),line))
    return alerts

def run(state,fetch,publish,log,dry_run=False,at=None):
    now=at or datetime.now(TZ)
    today=now.astimezone(TZ).date()
    h=state.setdefault("ep724",{"history":{},"delivered":{}})
    if h.get("checked_day")==today.isoformat() or h.get("retry_after",0)>now.timestamp(): return status(h)
    try:
        day=latest(fetch)
        if day.weekday()!=4 or not 0<=(today-day).days<=21: raise ValueError("Unexpected or stale reporting week")
        key=day.isoformat()
        if h.get("last_week")==key:
            h.update(checked_day=today.isoformat(),error="",retry_after=0)
            return status(h)
        hist=h["history"]
        for d in (day-timedelta(days=7),day):
            if d.isoformat() not in hist: hist[d.isoformat()]=week(fetch,d)
        initial = not h.get("last_week")
        for rail,group in sorted(analyze(hist,day).items()):
            if initial: continue
            ident=key+"|"+rail
            if ident in h["delivered"]: continue
            direct=[v for _,v in sorted(group["direct"],reverse=True)]
            context=[v for _,v in sorted(group["context"],reverse=True)]
            # Context alone must contain at least two independent measures; avoid duplicate volume alarms.
            measures=set()
            for line in context:
                measure=line.split(" / ",1)[-1].split(":")[0]
                if measure.startswith("trains holding"): measure="trains holding"
                if measure.startswith("carloads "): measure="carloads"
                if "cars not moved" in measure: measure="stationary cars"
                measures.add(measure)
            if not direct and len(measures)<2: continue
            title="DATA ALERT | EP724 "+rail+(" intermodal" if direct else " network watch")
            message=f"Reporting period ended {key}. Railroad-reported STB data.\n"
            if direct: message+="Intermodal changes:\n"+"\n".join(direct[:8])+"\n"
            if context: message+="Network/carload context (possible shared capacity pressure, not established intermodal impact):\n"+"\n".join(context[:6])
            if not dry_run:
                publish(title,message,LINK,priority=4 if direct else 3)
                log({"title":title,"source":BASE,"link":LINK,"published":key,"summary":message},("DATA",rail,"STB EP724"))
            h["delivered"][ident]=key
        cutoff=(day-timedelta(weeks=60)).isoformat()
        h["history"]={k:v for k,v in hist.items() if k>=cutoff}
        h["delivered"]={k:v for k,v in h["delivered"].items() if v>=cutoff}
        h.update(last_week=key,checked_day=today.isoformat(),error="",retry_after=0)
    except Exception as exc:
        h.update(error=str(exc)[:260],retry_after=now.timestamp()+3600)
    return status(h)

def status(h):
    return {k:v for k,v in h.items() if k not in ("history","delivered")}
