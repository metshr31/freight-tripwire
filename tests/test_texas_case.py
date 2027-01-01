from datetime import datetime, timedelta
from unittest import TestCase
import watcher
import texas_case as tx

CFG = watcher.load_json(watcher.WATCHLIST_FILE, None)
AT = datetime.fromisoformat("2027-01-04T08:05:00-05:00")
MEDIA = "SearchMedia.aspx?MediaVersionID=33b5290e-20b6-4357-a73b-0378ec8d86a7&amp;coa=cossup&amp;DT=BRIEFS&amp;MediaID=b554fdf1-89a7-490d-96f0-2eec1702e3be"

def row(day="12/31/2026", kind="Reply to Response to Petition filed", disposition="", remarks="Reply in Support of Petition for Review filed on behalf of Highway App, Inc.", document=MEDIA):
    link = f'<a href="{document}">PDF</a>' if document else ""
    return f"<tr><td>{day}</td><td>{kind}</td><td>{disposition}</td><td>{remarks}</td><td>{link}</td></tr>"

def page(events, briefs=None, case=tx.CASE):
    fields = "".join(f'<div class="row-fluid"><div><label class="form1">{k}</label></div><div class="span10">{v}</div></div>' for k,v in [("Case:",case),("Style:","HIGHWAY APP, INC."),("v.:","KENDANN TRANSPORT")])
    head = "<tr><th>Date</th><th>Event Type</th><th>Disposition</th><th>Remarks</th><th>Document</th></tr>"
    return f'<div id="panelTextSelection">{fields}</div><table id="ctl00_grdEvents">{head}{"".join(events)}</table><table id="ctl00_grdBriefs">{head}{"".join(briefs or [])}</table>'

class TexasCaseTests(TestCase):
    def test_exact_docket_and_dual_listing(self):
        rows=tx.parse(page([row()], [row(disposition="Petitioner")]))
        self.assertEqual(len(rows),1)
        x=rows[0]
        self.assertEqual(x["court_case_watch"],"26-0803")
        self.assertEqual(x["published"],"2026-12-31")
        self.assertTrue(x["link"].endswith("MediaID=b554fdf1-89a7-490d-96f0-2eec1702e3be"))
        self.assertEqual(watcher.label_item(x,CFG)[:2],("P2","Highway App"))
        self.assertIn(tx.source(),watcher.expanded_sources(CFG))
        self.assertEqual(watcher.item_key(x), watcher.item_key(tx.parse(page([row()]))[0]))

    def test_new_order_is_distinct_without_pdf(self):
        before=tx.parse(page([row()]))
        after=tx.parse(page([row("01/04/2027","Petition for Review granted","Granted","Court granted review",None),row()]))
        unseen={watcher.item_key(x) for x in after}-{watcher.item_key(x) for x in before}
        self.assertEqual(len(unseen),1)
        self.assertEqual(after[0]["link"],tx.URL)
        self.assertTrue(after[0]["court_material"])
        self.assertFalse(tx.parse(page([row(kind="Clerk's Record",document=None)]))[0]["court_material"])

    def test_quiet_seed_then_weekend_update(self):
        x=tx.parse(page([row("01/02/2027","Petition for Review granted","Granted","",None)]))[0]
        self.assertEqual(watcher.alert_freshness(x,120,AT),"unverified_publication_time")
        x.update(court_observed_after=(AT-timedelta(days=3)).isoformat(),court_observed_at=AT.isoformat())
        self.assertEqual(watcher.alert_freshness(x,120,AT),"fresh")
        self.assertEqual(watcher.alert_freshness(x,120,AT+timedelta(hours=3)),"unverified_publication_time")
        x["court_file_date"]="2026-12-30"
        self.assertEqual(watcher.alert_freshness(x,120,AT),"stale")

    def test_parse_fails_closed(self):
        for bad in [page([row()],case="26-0804"),page([row(document="https://example.com/SearchMedia.aspx")]),page([row(day="not a date")]),page(["<tr><td colspan='5'>Next</td></tr>"]),page([row()]).replace("grdBriefs","unknown"),page([])]:
            with self.assertRaises(ValueError):tx.parse(bad)

    def test_actual_watcher_seed_new_and_duplicate(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import copy
        prior = tx.parse(page([row()]))
        new = tx.parse(page([row("01/02/2027","Petition for Review granted","Granted","Court granted review",None),row()]))
        cfg=dict(CFG,ep724_enabled=False,port_operations_enabled=False,federal_register_reconciliation=False)
        with TemporaryDirectory() as tmp, patch.object(watcher,"STATE_FILE",Path(tmp,"seen.json")),patch.object(watcher,"HEALTH_FILE",Path(tmp,"health.json")),patch.object(watcher,"expanded_sources",return_value=[tx.source()]),patch.object(watcher,"publish") as publish,patch.object(watcher,"prepare_record",return_value=True),patch.object(watcher,"log_delivery"),patch.object(watcher,"remember_research_item"):
            real=watcher.alert_freshness
            for i,at in enumerate([AT-timedelta(days=3),AT,AT+timedelta(minutes=20)]):
                entries=copy.deepcopy(prior if i==0 else new)
                with patch.object(watcher,"now",return_value=at.isoformat()),patch.object(watcher,"collect_completed",return_value=[(tx.source(),(entries,None))]),patch.object(watcher,"alert_freshness",side_effect=lambda item,age:real(item,age,at)):
                    self.assertEqual(watcher.run(cfg),0)
                self.assertEqual(publish.call_count,0 if i==0 else 1)
            seen=watcher.load_json(Path(tmp,"seen.json"),{})["seen"]
            self.assertTrue(all(r.get("court_case_watch")==tx.CASE for r in seen.values()))
