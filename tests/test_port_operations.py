import unittest
from datetime import datetime
from unittest.mock import Mock
import port_operations as p

def fixture(kind, day="2026-12-04", aged=1000):
    if kind=="rail":
        tables=[{"caption":"Last four weeks, Port of "+port+": report",
                 "columns":["Report date","Waiting for rail","9+ days","9+ share","BNSF 9+ days","Union Pacific 9+ days"],
                 "rows":[["Dec 4, 2026","2,000",str(aged),str(aged/20)+"%","700 (35%)","300 (15%)"],["Nov 25, 2026","2,000","500","25%","350 (17.5%)","150 (7.5%)"]]} for port in ["Los Angeles","Long Beach"]]
    else:
        tables=[{"columns":["Report date","Import boxes on terminal","5-8 days","9+ days","9+ share"],
                 "rows":[["Dec 4, 2026","2,000","200",str(aged),str(aged/20)+"%"],["Nov 25, 2026","2,000","200","500","25%"]]}]
    return {"source":"Port reports","data_through":day,"tables":tables,"series":[]}

class PortTests(unittest.TestCase):
    def test_parse_counts_and_railroads(self):
        obs,day,source=p.parse("rail",fixture("rail"))
        self.assertEqual(obs[day]["Los Angeles"]["aged"],1000)
        self.assertEqual(obs[day]["Long Beach / BNSF"]["aged"],700)
    def test_change_thresholds(self):
        obs,day,_=p.parse("imports",fixture("imports"))
        self.assertTrue(any("+100.0%" in x for x in p.signals(obs,day,"Los Angeles / all imports")))
    def test_initial_baseline_silent_and_daily_dedup(self):
        import json
        fetch=Mock(side_effect=lambda url,**kw:json.dumps(fixture("rail" if url==p.SOURCES["rail"] else "imports")))
        publish=Mock(); log=Mock(); state={}
        at=datetime(2026,12,6,12,tzinfo=p.TZ)
        p.run(state,fetch,publish,log,at=at)
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(publish.call_count,0)
        p.run(state,fetch,publish,log,at=at)
        self.assertEqual(fetch.call_count,2)
    def test_stale_data_rejected(self):
        import json
        state={}
        p.run(state,lambda url,**kw:json.dumps(fixture("rail" if url==p.SOURCES["rail"] else "imports")),Mock(),Mock(),at=datetime(2026,12,12,12,tzinfo=p.TZ))
        self.assertIn("stale",state["port_operations"]["rail"]["error"])
if __name__=="__main__":
    unittest.main()
