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
def modern_rail():
    return {
        "source": "Port of Los Angeles and Port of Long Beach daily reports",
        "data_through": "2026-12-10",
        "tables": [
            {"caption": "Each port's latest report",
             "columns": ["Port", "Report date", "Waiting for on-dock rail", "At 9+ days", "9+ share"],
             "rows": [["Los Angeles", "Dec 4, 2026", "18,199", "7,695", "42.3%"],
                      ["Long Beach", "Dec 10, 2026", "26,799", "8,619", "32.2%"]]},
            {"caption": "Last four weeks, Port of Los Angeles: one report per week",
             "columns": ["Report date", "Days since prior report", "Waiting for on-dock rail",
                         "At 9+ days", "9+ share", "BNSF at 9+ (share of BNSF)"],
             "rows": [["Dec 4, 2026", "9", "18,199", "7,695", "42.3%", "5,921 (48.6%)"]]},
            {"caption": "By terminal, Port of Long Beach (report of Dec 10, 2026), most aged first",
             "columns": ["Terminal", "Waiting for on-dock rail", "At 9+ days", "9+ share"],
             "rows": [["Total Terminals International (TTI)", "11,791", "3,587", "30.4%"]]},
            {"caption": "Same report date at both ports: Dec 4, 2026",
             "columns": ["Port", "Waiting for on-dock rail", "At 9+ days", "9+ share"],
             "rows": [["Long Beach", "25,242", "10,272", "40.7%"]]},
            {"caption": "By railroad, Port of Long Beach (report of Dec 10, 2026)",
             "columns": ["Railroad", "Waiting for on-dock rail", "At 9+ days",
                         "9+ share of that railroad's containers", "Part of the port's 9+ count"],
             "rows": [["BNSF", "21,511", "6,103", "28.4%", "70.8%"]]},
        ],
    }


def modern_imports():
    return {
        "source": "Port of Los Angeles Cargo Operations Dashboard",
        "data_through": "2026-12-04",
        "tables": [{"caption": "Last four weeks, Port of Los Angeles: one report per week",
                    "columns": ["Report date", "Days since prior report", "All import containers",
                                "5–8 days", "9+ days", "9+ share"],
                    "rows": [["Dec 4, 2026", "9", "44,686", "3,968", "13,294", "29.7%"]]}],
        "aux_series": [
            {"label": "All import containers", "unit": "containers", "points": [
                {"date": "2026-12-03", "value": 47601}, {"date": "2026-12-04", "value": 44686}]},
            {"label": "At 9+ days", "unit": "containers", "points": [
                {"date": "2026-12-02", "value": 13774}, {"date": "2026-12-04", "value": 13294}]},
        ],
        "series": [{"label": "9+ day share", "unit": "percent", "points": [
            {"date": "2026-12-03", "value": 28.827125}, {"date": "2026-12-04", "value": 29.74981}]}],
    }


class CurrentSchemaTests(unittest.TestCase):
    def test_new_headers_preserve_each_ports_dates_and_railroad_denominator(self):
        obs, through, _ = p.parse("rail", modern_rail())
        self.assertEqual(through, "2026-12-10")
        self.assertNotIn("Los Angeles", obs[through])
        self.assertNotIn("Long Beach", obs["2026-12-04"])
        self.assertEqual(obs["2026-12-04"]["Los Angeles"]["waiting"], 18199)
        self.assertEqual(obs[through]["Long Beach"]["aged"], 8619)
        self.assertEqual(obs[through]["Long Beach / terminal Total Terminals International (TTI)"]["aged"], 3587)
        self.assertEqual(obs[through]["Long Beach / BNSF"]["share_basis"], "railroad")
        self.assertAlmostEqual(obs[through]["Long Beach / BNSF"]["share"], 28.37, places=1)

    def test_import_aux_dates_are_not_cross_filled(self):
        obs, through, _ = p.parse("imports", modern_imports())
        name = "Los Angeles / all imports"
        self.assertEqual(obs[through][name]["waiting"], 44686)
        self.assertEqual(obs[through][name]["aged"], 13294)
        self.assertNotIn("waiting", obs["2026-12-03"][name])
        self.assertNotIn("2026-12-02", obs)
        source = modern_imports()
        source["tables"] = []
        source["aux_series"][1]["points"].pop()
        with self.assertRaisesRegex(ValueError, "Missing counts"):
            p.parse("imports", source)

    def test_missing_required_field_and_conflicting_duplicate_fail_closed(self):
        raw = modern_rail()
        raw["tables"][0]["rows"][1][3] = None
        with self.assertRaisesRegex(ValueError, "Missing value"):
            p.parse("rail", raw)
        raw = modern_imports()
        raw["aux_series"][1]["points"][1]["value"] = 100
        with self.assertRaisesRegex(ValueError, "Conflicting counts"):
            p.parse("imports", raw)

    def test_port_status_distinguishes_partial_stale_and_suppresses_old_data(self):
        publish, log = Mock(), Mock()
        old_lb = {"waiting": 10000, "aged": 3500, "share": 35}
        old_la = {"waiting": 10000, "aged": 3700, "share": 37}
        state = {"port_operations": {"rail": {"history": {
            "2026-12-09": {"Long Beach": old_lb},
            "2026-12-03": {"Los Angeles": old_la},
        }, "alerted": {}}}}
        def fetch(url, **_):
            return modern_rail() if url == p.SOURCES["rail"] else modern_imports()
        snapshot = p.run(state, fetch, publish, log, at=datetime(2026, 12, 11, 10, tzinfo=p.TZ))
        self.assertEqual(snapshot["rail"]["coverage"], "partial")
        self.assertEqual(snapshot["rail"]["latest_count_report_dates"],
                         {"Los Angeles": "2026-12-04", "Long Beach": "2026-12-10"})
        self.assertEqual(snapshot["rail"]["stale_series"], ["Los Angeles"])
        self.assertEqual(snapshot["imports"]["coverage"], "stale")
        publish.assert_called_once()
        alert = publish.call_args.args[1]
        self.assertIn("Long Beach (2026-12-10)", alert)
        self.assertNotIn("Los Angeles (2026-12-04)", alert)
        self.assertNotIn("import dwell", publish.call_args.args[0])
        self.assertEqual(log.call_args.args[0]["published"], "2026-12-10")
        p.run(state, fetch, publish, log, at=datetime(2026, 12, 11, 12, tzinfo=p.TZ))
        publish.assert_called_once()

    def test_legacy_share_basis_is_not_compared_to_explicit_railroad_share(self):
        name = "Los Angeles / BNSF"
        obs = {"2026-11-29": {name: {"share": 5}},
               "2026-12-06": {name: {"share": 35, "share_basis": "railroad"}}}
        self.assertEqual(p.signals(obs, "2026-12-06", name), [])


if __name__ == "__main__":
    unittest.main()
