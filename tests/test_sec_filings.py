import json
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import sec_filings
import watcher
from research_output import coverage

ACCESSION = "0001193125-26-493862"
ACCEPTED = "2026-12-11T12:45:06.000Z"
INDEX = "https://www.sec.gov/Archives/edgar/data/940942/000119312526493862/" + ACCESSION + "-index.htm"
ISSUER = {"company": "Hub Group", "cik": "0000940942"}


def payload(**kwargs):
    recent = {"form": ["8-K", "4"], "accessionNumber": [ACCESSION, "ignored"],
              "acceptanceDateTime": [ACCEPTED, "ignored"]}
    recent.update(kwargs)
    return json.dumps({"cik": "0000940942", "filings": {"recent": recent}})


class SecIssuerTests(unittest.TestCase):
    def test_hub_8k_collection_freshness_label_and_dedup(self):
        spec = next(sec_filings.issuer_sources([ISSUER]))
        with patch.object(watcher, "fetch", return_value=payload()) as fetch:
            entries, error = watcher.collect_source(spec)
        fetch.assert_called_once_with("https://data.sec.gov/submissions/CIK0000940942.json", sec=True)
        self.assertIsNone(error)
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["link"], INDEX)
        self.assertEqual(entry["published"], "2026-12-11T12:45:06+00:00")
        cfg = watcher.load_json(watcher.WATCHLIST_FILE, {})
        self.assertEqual(watcher.label_item(entry, cfg)[:2], ("P2", "Hub Group"))
        self.assertEqual(watcher.freshness_verdict(entry, at=datetime(2026, 12, 11, 13, tzinfo=timezone.utc)), "fresh")
        self.assertEqual(watcher.freshness_verdict(entry, at=datetime(2026, 12, 11, 17, tzinfo=timezone.utc)), "stale")
        atom = f'<feed><entry><title>8-K - Hub Group, Inc.</title><link href="{INDEX}"/><updated>2026-12-11T07:45:06-05:00</updated></entry></feed>'
        general = watcher.rss_items(atom, "https://www.sec.gov/cgi-bin/browse-edgar")[0]
        self.assertEqual(watcher.publication_timestamp(general["published"]), watcher.publication_timestamp(entry["published"]))
        self.assertEqual(watcher.item_key(entry), watcher.item_key(general))
        self.assertFalse(watcher.rss_items(atom, "https://example.com/feed")[0]["published"])

    def test_unusable_data_is_not_coverage(self):
        _, url, spec = next(sec_filings.issuer_sources([ISSUER]))
        for raw in (payload(form=["8-K"]), payload(acceptanceDateTime=["2026-12-11", "ignored"]),
                    payload().replace("0000940942", "0000123456")):
            with self.assertRaises(ValueError):
                sec_filings.parse(raw, spec, url)
        with self.assertRaises(ValueError):
            list(sec_filings.issuer_sources([dict(ISSUER, cik="1/other")]))

    def test_sec_destination_validation_uses_declared_contact(self):
        with patch.dict(os.environ, {"SEC_USER_AGENT": "Test project test@example.com"}), patch.object(
            watcher, "final_destination", return_value=INDEX
        ) as verify:
            self.assertTrue(watcher.prepare_record({"entry": {"link": INDEX}}))
            verify.assert_called_once_with(INDEX, "Test project test@example.com")
        with patch.dict(os.environ, {"SEC_USER_AGENT": ""}), patch.object(watcher, "final_destination") as verify:
            self.assertFalse(watcher.prepare_record({"entry": {"link": INDEX}}))
            verify.assert_not_called()

    def test_daily_report_surfaces_edgar_gap(self):
        sec = {"configured": False, "registered": 4, "successful": 0, "skipped_missing_contact": 4}
        t = ACCEPTED
        out = coverage({"last_run_utc": t, "checked_sources": 2, "successful_sources": 2,
                        "source_count": 6, "edgar_coverage": sec}, {"started_at": t})
        self.assertEqual(out["state"], "incomplete")
        self.assertEqual(out["edgar_coverage"], sec)

class CanadianNationalIssuerTests(unittest.TestCase):
    def test_cn_food_false_positives_and_verified_cn(self):
        cfg = watcher.load_json(watcher.WATCHLIST_FILE, {})
        source = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&output=atom"
        for accession in ["0001213900-26-133017","0001213900-26-134505"]:
            link = f"https://www.sec.gov/Archives/edgar/data/1901203/{accession.replace('-', '')}/{accession}-index.htm"
            entry = {"title":"8-K - CN Healthy Food Tech Group Corp. (0001901203) (Filer)","summary":"Filed; Item 5.08 Shareholder Nominations","link":link,"source":source}
            self.assertIsNone(watcher.label_item(entry,cfg))
            entry["title"]="8-K - Canadian National Railway name mentioned, unverified issuer"
            self.assertIsNone(watcher.label_item(entry,cfg))
        legit = {"title":"6-K - CN (0000016868) (Filer)","source":source,"link":"https://www.sec.gov/Archives/edgar/data/16868/000001686826000041/0000016868-26-000041-index.htm","summary":""}
        self.assertEqual(watcher.label_item(legit,cfg)[:2],("P2","Canadian National"))
        self.assertEqual(sec_filings.filing_cik(legit["link"]),"0000016868")
        self.assertIsNone(sec_filings.filing_cik(legit["link"].replace("www.sec.gov","www.sec.gov.example")))
        # Unrelated direct/market-wide Hub Group coverage preserved.
        self.assertEqual(watcher.label_item(dict(legit,title="8-K - Hub Group",link=INDEX),cfg)[:2],("P2","Hub Group"))
    def test_foreign_issuer_forms_and_canonical_duplicate(self):
        cfg=watcher.load_json(watcher.WATCHLIST_FILE,{})
        cn=next(x for x in watcher.expanded_sources(cfg) if x[0]=="sec:issuer:0000016868")
        acc=["0000016868-26-000041","0001104659-26-010352","0000016868-26-000042"]
        raw=json.dumps({"cik":16868,"filings":{"recent":{"form":["6-K","40-F","4"],"accessionNumber":acc,"acceptanceDateTime":[ACCEPTED]*3}}})
        with patch.object(watcher,"fetch",return_value=raw) as fetch:
            rows,err=watcher.collect_source(cn)
        self.assertIsNone(err)
        self.assertEqual(len(rows),2)
        fetch.assert_called_once_with("https://data.sec.gov/submissions/CIK0000016868.json",sec=True)
        self.assertTrue(all(watcher.label_item(r,cfg)[1]=="Canadian National" for r in rows))
        general={"title":"6-K - CANADIAN NATIONAL RAILWAY CO","source":"https://www.sec.gov/cgi-bin/browse-edgar","link":rows[0]["link"]}
        self.assertEqual(watcher.item_key(rows[0]),watcher.item_key(general))
