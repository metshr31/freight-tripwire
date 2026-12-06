import unittest
from urllib.error import HTTPError
from freshness import timestamp
import quarantine

class QuarantineTests(unittest.TestCase):
    def test_initial_manual_hold(self):
        h = {}
        quarantine.initialize(h, {"url":"https://example.org/feed","status":"quarantined","retry":"manual"}, "https://example.org/feed", 100)
        self.assertFalse(quarantine.due(h, 10000000))
    def test_daily_recovery_requires_two_dated_probes(self):
        h = {"quarantined":True}
        entries = [{"title":"Railroad service disruption reported","link":"https://example.org/story","published":"2026-12-06T15:00:00Z"}]
        self.assertFalse(quarantine.recovered(h, entries, timestamp, 100))
        self.assertFalse(quarantine.due(h, 101))
        self.assertTrue(quarantine.recovered(h, entries, timestamp, 86500))
        self.assertFalse(h["quarantined"])
    def test_navigation_does_not_recover(self):
        h = {"quarantined":True,"recovery_successes":1}
        self.assertFalse(quarantine.recovered(h,[{"title":"Browse the news archive","link":"https://example.org/news","published":"2026-12-06T15:00:00Z"}],timestamp,100))
        self.assertEqual(h["recovery_successes"],0)
    def test_retry_after(self):
        err = HTTPError("https://example.org",429,"rate limited",{"Retry-After":"172800"},None)
        self.assertEqual(quarantine.retry_delay(err,100),172800)
    def test_permanent_failure(self):
        h = {"failures":1}
        quarantine.failure(h,HTTPError("https://example.org",404,"missing",{},None),100)
        self.assertTrue(h["quarantined"])
        self.assertFalse(quarantine.due(h,9999999))

if __name__ == "__main__":
    unittest.main()
