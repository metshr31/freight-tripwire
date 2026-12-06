"""Read-only public port data probe; no authentication or alert delivery."""
import json, re
from urllib.request import Request, urlopen
from urllib.parse import urljoin, urlsplit
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor

TARGETS = {
    "LA operations": "https://portoflosangeles.org/business/operations",
    "LA Signal": "https://signal.portoptimizer.com/",
    "LA Control Tower": "https://tower.portoptimizer.com/",
    "LB operations": "https://polb.com/business/port-operations",
    "Dwell rail JSON": "https://the-dwell.com/api/v1/series/boxdwell/rail-dwell-la-long-beach.json",
    "Dwell LA JSON": "https://the-dwell.com/api/v1/series/boxdwell/los-angeles-import-containers.json",
}
def probe(pair):
    name,url=pair
    out={"name":name,"url":url}
    try:
        with urlopen(Request(url,headers={"User-Agent":"FreightTripwire port data research/1.0","Accept":"*/*"}),timeout=25) as r:
            raw=r.read(8000000)
            out.update(status=r.status, final_url=r.url, content_type=r.headers.get("Content-Type"), bytes=len(raw))
        if "json" in (out["content_type"] or "") or url.endswith(".json"):
            d=json.loads(raw)
            out.update(data_as_of=d.get("data_as_of"), data_through=d.get("data_through"), source=d.get("source"), series=[{"label":s.get("label"),"unit":s.get("unit"),"count":len(s.get("points",[])),"latest":s.get("points",[])[-3:]} for s in d.get("series",[])],tables=[{"caption":t.get("caption"),"columns":t.get("columns"),"rows":t.get("rows",[])[:3]} for t in d.get("tables",[])])
        else:
            soup=BeautifulSoup(raw,"html.parser")
            out["title"]=soup.title.get_text(" ",strip=True) if soup.title else ""
            out["links"]=[{"text":a.get_text(" ",strip=True)[:150],"url":urljoin(out["final_url"],a["href"])} for a in soup.select("a[href]") if re.search(r"rail|dwell|cargo|signal|download|\.xlsx|\.csv|\.pdf",a.get_text(" ",strip=True)+" "+a["href"],re.I)][:80]
            out["frames"]=[urljoin(out["final_url"],i["src"]) for i in soup.select("iframe[src]")]
            out["scripts"]=[urljoin(out["final_url"],i["src"]) for i in soup.select("script[src]")][:30]
            out["metric_text"]=[x[:220] for x in soup.stripped_strings if re.search(r"rail dwell|on.dock rail|rail.bound|container dwell",x,re.I)][:30]
    except Exception as e:
        out["error"]=str(e)
    print(json.dumps(out,ensure_ascii=False),flush=True)
if __name__=="__main__":
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(probe,TARGETS.items()))
