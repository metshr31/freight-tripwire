import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.request import Request

import publisher_policy as policy
import research_output as output
import watcher


D = datetime(2026, 12, 9, 19, 45, tzinfo=timezone.utc)
LABEL = ("P1", "Test railway", "Official source")
PUBLISHED = "2026-12-09T19:40:00+00:00"


def article(url):
    return {"title": "Test railway launches freight service",
            "link": url, "source": "https://www.example.org/feed",
            "published": PUBLISHED, "primary_company": "Test railway"}


class ReviewPolicyTests(unittest.TestCase):
    def test_domains_aliases_and_redirect_queries(self):
        for value in ["https://NEWS.FreightWaves.com./new",
                      "https://content.gosonar.com/daily",
                      "https://www.example.org/redirect?url=https%3A%2F%2Fwww.freightwaves.com%2Fnews"]:
            self.assertTrue(policy.excluded_url(value), value)
        self.assertFalse(policy.excluded_url("https://freightwaves.com.example.org/item"))
        self.assertTrue(policy.excluded_entry({"discovery_name": "FreightWaves"}))
        self.assertFalse(policy.public_url("https://example.com/path?access_token=do-not-include"))
        self.assertFalse(policy.public_url("http://127.0.0.1/article"))

    def test_redirect_is_blocked_before_following(self):
        handler = policy._RedirectPolicy()
        for target in ["https://www.freightwaves.com/news/a", "https://www.gosonar.com/x"]:
            with self.subTest(target=target), self.assertRaises(policy.ExcludedSource):
                handler.redirect_request(Request("https://example.org/article", method="HEAD"),
                                         None, 302, "Found", {}, target)

    def test_allowed_host_returned_by_article_probe(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.geturl.return_value = "https://news.example.org/item"
        with patch.object(policy.socket, "getaddrinfo", return_value=[
            (2, 1, 6, "", ("8.8.8.8", 443))]), patch.object(policy, "build_opener") as opener:
            opener.return_value.open.return_value = response
            self.assertEqual(policy.final_destination("https://example.org/item", "test-agent"),
                             "https://news.example.org/item")

    def test_fetch_final_url_before_parser_body(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.geturl.return_value = "https://www.freightwaves.com/feed"
        with patch.object(watcher.urllib.request, "urlopen", return_value=response):
            with self.assertRaises(policy.ExcludedSource):
                watcher.fetch("https://example.org/feed")
        response.read.assert_not_called()

    def test_direct_publish_rejects_excluded_link_without_http(self):
        with patch.dict(watcher.os.environ, {"NTFY_TOPIC": "test-topic"}), patch.object(
            watcher.urllib.request, "urlopen"
        ) as request:
            with self.assertRaises(policy.ExcludedSource):
                watcher.publish("Test alert", "Synthetic test", "https://www.gosonar.com/article")
        request.assert_not_called()

    def test_old_pending_redirect_and_allowed_offline_run(self):
        current = datetime.now(timezone.utc).isoformat()
        allowed = article("https://example.org/article")
        opaque = article("https://example.org/out")
        direct = article("https://www.freightwaves.com/article")
        for item in [allowed, opaque, direct]:
            item["published"] = current
        status = {"version": 2, "seen": {}, "sources": {"rss": {"seeded": True, "failures": 0}}}
        for n, item in enumerate((opaque, direct)):
            status["seen"][f"legacy{n}"] = {"first_seen": current, "title": item["title"],
                                           "status": "pending", "entry": item, "label": LABEL}
        config = dict(watcher.load_json(watcher.WATCHLIST_FILE, None),
                      port_operations_enabled=False, ep724_enabled=False)
        def resolve(link, agent):
            if link.endswith("/out"):
                raise policy.ExcludedSource()
            self.assertEqual(link, allowed["link"])
            return "https://news.example.org/canonical"

        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            state_file = tmp / "seen_items.json"
            state_file.write_text(json.dumps(status))
            with patch.multiple(watcher, STATE_FILE=state_file, HEALTH_FILE=tmp / "health.json",
                                LOG_FILE=tmp / "alerts.jsonl"), patch.object(
                watcher, "expanded_sources", return_value=[("rss", allowed["source"], False)]
            ), patch.object(watcher, "collect_completed", return_value=[
                (("rss", allowed["source"], False), ([allowed], None))
            ]), patch.object(watcher, "final_destination", side_effect=resolve), patch.object(
                watcher, "publish"
            ) as publish:
                self.assertEqual(watcher.run(config), 0)
                self.assertEqual(publish.call_count, 1)
                journal = [json.loads(line) for line in watcher.LOG_FILE.read_text().splitlines()]
                self.assertEqual(len(journal), 1)
                self.assertEqual(journal[0]["link"], "https://news.example.org/canonical")
                saved = json.loads(state_file.read_text())
                self.assertEqual(saved["seen"]["legacy0"]["status"], "excluded")
                self.assertEqual(saved["seen"]["legacy1"]["status"], "excluded")
                self.assertEqual(len(saved["research_items"]), 1)


class OutputTests(unittest.TestCase):
    def test_export_only_dated_primary_and_minimal_fields(self):
        state = {}
        approved = article("https://news.example.org/item")
        approved.update(resolved_url=approved["link"], summary="private scratch excerpt")
        output.remember_research_item(state, approved, LABEL, D.isoformat())
        not_primary = dict(approved, primary_company=None, resolved_url="https://example.net/secondary")
        output.remember_research_item(state, not_primary, LABEL, D.isoformat())
        output.remember_research_item(state, dict(approved, published="2026-12-09"), LABEL, D.isoformat())
        blocked = dict(approved, resolved_url="https://www.freightwaves.com/article")
        output.remember_research_item(state, blocked, LABEL, D.isoformat())
        items = output.research_items(state, D)
        self.assertEqual(len(items), 1)
        self.assertNotIn("summary", items[0])
        self.assertEqual(items[0]["published_at"], PUBLISHED)

    def test_operations_counts_distinct_slots_and_holds_stale_health(self):
        rows = [{"slot": "2026-12-09T13:00:00+00:00", "status": s} for s in ("running", "success", "running")]
        rows.append({"slot": "2026-12-09T13:20:00+00:00", "status": "failure"})
        summary = output.schedule_report(rows, rows[-1], D)
        self.assertEqual(summary["expected_slots_full_day"], 34)
        self.assertEqual(summary["successful_slots"], 1)
        self.assertEqual(summary["failed_slots"], 1)
        self.assertIn("08:40", summary["unclaimed_slots"])
        self.assertEqual(output.coverage({"last_run_utc": PUBLISHED},
                                         {"started_at": D.isoformat()})["state"], "unknown")
        recent = {"last_run_utc": D.isoformat(), "checked_sources": 4,
                  "successful_sources": 3, "source_count": 6,
                  "sources": {"official:foo": {"failures": 5, "error": "do-not-copy"}}}
        coverage = output.coverage(recent, {"started_at": D.isoformat()})
        self.assertEqual(coverage["state"], "incomplete")
        self.assertEqual(coverage["repeat_failure_counts"], {"STB official": 1})
        self.assertNotIn("do-not-copy", json.dumps(coverage))


if __name__ == "__main__":
    unittest.main()
