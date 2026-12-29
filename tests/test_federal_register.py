"""Offline Federal Register reconciliation regressions."""
import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import watcher
import federal_register as fr

CFG=json.loads(Path(watcher.WATCHLIST_FILE).read_text())
TODAY=fr.day_now()
def published(number,title,abstract,agency,day=TODAY,kind="Notice"):
    return {"document_number":number,"title":title,"abstract":abstract,"type":kind,
            "agencies":[{"slug":agency}],"publication_date":day,
            "html_url":"https://www.federalregister.gov/documents/"+day.replace("-","/")+"/"+number+"/notice"}
def batch(*rows):
    return json.dumps({"count":len(rows),"results":list(rows)})

class RegisterReconciliation(unittest.TestCase):
    def test_full_scope_and_generic_heading(self):
        rows=fr.parse(batch(
            published("2026-26369","West Coast Marine Terminal Operators Agreement","Investigation into gate access and traffic mitigation at marine terminals","federal-maritime-commission"),
            published("2026-26370","Notice of Proposed Rulemaking","New compliance requirements for commercial motor vehicles","customs-and-border-protection-bureau",""+TODAY,"Proposed Rule"),
            published("2026-26371","Notice of administrative review","Duties on passenger vehicle and light truck tires","international-trade-administration"),
            published("2026-26372","Performance Review Board","Appointment of personnel","federal-maritime-commission")
        ), lambda *a,**k: "",watcher.normal,day=TODAY)
        self.assertEqual(len(rows),4)
        self.assertEqual([r["fr_material"] for r in rows],[True,True,False,False])
        self.assertEqual(watcher.label_item(rows[0],CFG)[0],"P2")
        self.assertEqual(watcher.alert_freshness(rows[0],120),"fresh")
        self.assertEqual(rows[0]["published"],TODAY)
        self.assertEqual(watcher.freshness_verdict(rows[0],120),"unverified_publication_time")

    def test_early_filing_and_reconciliation_share_document_number(self):
        row={"document_number":"2026-26370","title":"Investigation",
             "agencies":[{"slug":"customs-and-border-protection-bureau"}],"type":"Notice",
             "filed_at":TODAY+"T08:45:00-05:00",
             "pdf_url":"https://public-inspection.federalregister.gov/2026-26370.pdf",
             "raw_text_url":"https://www.federalregister.gov/public-inspection/raw_text/202/626/370.txt"}
        e=fr.parse(batch(row),lambda *a,**k:"Investigation into commercial motor vehicle compliance",watcher.normal,inspection=True)[0]
        later=fr.parse(batch(published("2026-26370","Generic title","Commercial motor vehicle compliance investigation","customs-and-border-protection-bureau")),lambda *a,**k:"",watcher.normal,day=TODAY)[0]
        self.assertEqual(fr.document_number(e),fr.document_number(later))
        with tempfile.TemporaryDirectory() as tmp, patch.object(watcher,"LOG_FILE",Path(tmp)/"alerts.jsonl"):
            self.assertNotIn("2026-26370",watcher.federal_register_alerted({"ignored":{"status":"ignored","fr_document_number":"2026-26370"}},120))
            self.assertIn("2026-26370",watcher.federal_register_alerted({"sent":{"status":"sent","fr_document_number":"2026-26370"}},120))
            watcher.LOG_FILE.write_text(json.dumps({"link":later["link"]})+"\n")
            self.assertIn("2026-26370",watcher.federal_register_alerted({},120))

    def test_delayed_issue_and_old_notice(self):
        at=datetime.datetime(2027,1,4,9,tzinfo=fr.ET)
        row=published("2027-00001","Intermodal rail service rule","New freight provisions","surface-transportation-board",day="2027-01-01",kind="Rule")
        item=fr.parse(batch(row),lambda *a,**k:"",watcher.normal,day="2027-01-01")[0]
        self.assertEqual(watcher.alert_freshness(item,120,at),"stale")
        item["fr_delayed_checked_day"]="2027-01-04"
        self.assertEqual(watcher.alert_freshness(item,120,at),"fresh")
        self.assertEqual(watcher.alert_freshness(item,120,at+datetime.timedelta(days=1)),"stale")

    def test_zero_issue_and_bad_response(self):
        self.assertEqual(fr.parse('{"count":0}',lambda *a,**k:"",watcher.normal,day=TODAY),[])
        with self.assertRaises(ValueError):
            fr.parse('{"count":2,"results":[]}',lambda *a,**k:"",watcher.normal,day=TODAY)
        self.assertEqual(fr.document_number({"link":"https://www.example.com/documents/2026-26369/"}),None)

    def test_network_body_gap_does_not_hide_remaining_issue(self):
        row=published("2026-26369","Generic investigation",None,"surface-transportation-board")
        row["raw_text_url"]="https://www.federalregister.gov/documents/full_text/text/"+TODAY.replace("-","/")+"/2026-26369.txt"
        def failed(*a,**k): raise OSError("unavailable")
        e=fr.parse(batch(row,published("2026-26370","Commercial truck rule","Freight rule","surface-transportation-board",kind="Rule")),failed,watcher.normal,day=TODAY)
        self.assertEqual(len(e),2)
        self.assertEqual(e[0]["fr_body_status"],"unavailable")
        self.assertTrue(e[1]["fr_material"])

    def test_mocked_end_to_end_issue_does_not_repeat_sent_filing(self):
        specs=[("official:fr-public-inspection",fr.PI,False),("official:fr-daily-issue",fr.ISSUE,False)]
        cfg={**CFG,"port_operations_enabled":False,"ep724_enabled":False}
        now=datetime.datetime.now(datetime.timezone.utc).isoformat()
        early={"title":"Truck freight rule","summary":"New freight rule","link":"https://public-inspection.federalregister.gov/2026-26369.pdf","published":now,"source":fr.PI,"fr_document_number":"2026-26369","fr_pass":"inspection","fr_material":True}
        published_rows=fr.parse(batch(
            published("2026-26369","Truck freight rule","New freight rule","surface-transportation-board",kind="Rule"),
            published("2026-26370","Formal investigation","New motor carrier investigation","customs-and-border-protection-bureau")
        ),lambda *a,**k:"",watcher.normal,day=TODAY)
        with tempfile.TemporaryDirectory() as tmp, patch.object(watcher,"STATE_FILE",Path(tmp)/"seen.json"), patch.object(watcher,"HEALTH_FILE",Path(tmp)/"health.json"), patch.object(watcher,"LOG_FILE",Path(tmp)/"alerts.jsonl"), patch.object(watcher,"expanded_sources",return_value=specs), patch.object(watcher,"prepare_record",return_value=True), patch.object(watcher,"publish") as push, patch.object(watcher,"remember_research_item"):
            # Initial baseline; no old alerts.
            with patch.object(watcher,"collect_completed",return_value=[(specs[0],([],None)),(specs[1],([],None))]):
                self.assertEqual(watcher.run(cfg),0)
            with patch.object(watcher,"collect_completed",return_value=[(specs[0],([early],None)),(specs[1],([],None))]):
                self.assertEqual(watcher.run(cfg),0)
            self.assertEqual(push.call_count,1)
            with patch.object(watcher,"collect_completed",return_value=[(specs[0],([],None)),(specs[1],(published_rows,None))]):
                self.assertEqual(watcher.run(cfg),0)
            self.assertEqual(push.call_count,2) # only the previously missed document
            self.assertIn("Formal investigation",push.call_args.args[1])
            with patch.object(watcher,"collect_completed",return_value=[(specs[0],([],None)),(specs[1],(published_rows,None))]):
                self.assertEqual(watcher.run(cfg),0)
            self.assertEqual(push.call_count,2)
