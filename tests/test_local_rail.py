"""Local/Congress rail collection and freshness regression tests."""
from datetime import datetime, timezone
from xml.sax.saxutils import escape
from unittest import TestCase
from unittest.mock import patch

import watcher
from watcher import freshness_verdict, resolve_publication_time


class LocalRailTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = watcher.load_json(watcher.WATCHLIST_FILE, None)
        cls.sources = {s[0]: s for s in watcher.expanded_sources(cls.cfg)}

    def collect(self, sid, payload):
        source = self.sources["discovery:" + sid]
        with patch.object(watcher, "fetch", return_value=payload):
            entries, error = watcher.collect_source(source)
        self.assertIsNone(error)
        self.assertTrue(entries)
        return entries

    def rss(self, sid, title, summary="", link=None):
        url = link or self.sources["discovery:" + sid][1] + "story"
        return self.collect(sid, f"""<rss><channel><item>
          <title>{escape(title)}</title><description>{escape(summary)}</description>
          <link>{escape(url)}</link><pubDate>Wed, 16 Dec 2026 18:08:55 GMT</pubDate>
          </item></channel></rss>""")[0]

    def test_official_release_provider_and_verified_publication(self):
        title = "Moreno Demands Norfolk Southern Restore Quality Service for Ohio Business"
        url = "https://www.moreno.senate.gov/newsroom/press-releases/moreno-demands-norfolk-southern-restore-quality-service-for-ohio-business/"
        item = self.collect("moreno-senate-rail", f"""
        <div class="e-loop-item"><span><a href="{url}">{title}</a></span>
        <p>Letter concerning freight service to two Ohio plants.</p></div>""")[0]
        self.assertEqual(watcher.label_item(item, self.cfg),
                         ("P2", "Norfolk Southern", "PRIMARY SOURCE — Sen. Bernie Moreno newsroom"))
        now = datetime(2026, 12, 16, 19, tzinfo=timezone.utc)
        self.assertEqual(freshness_verdict(item, 120, at=now), "unverified_publication_time")
        article = '''<script type="application/ld+json">{"@type":"Article",
           "datePublished":"2026-12-16T18:08:55+00:00",
           "dateModified":"2026-12-16T19:42:33+00:00"}</script>'''
        self.assertTrue(resolve_publication_time(item, lambda *args, **kwargs: article, {"moreno.senate.gov"}))
        self.assertEqual(freshness_verdict(item, 120, at=now), "fresh")
        self.assertNotEqual(freshness_verdict(item, 120, at=now.replace(hour=21)), "fresh")

    def test_publisher_reports_are_not_primary(self):
        a = self.rss("fox8-iteam-rail", "Sen. Moreno demands answers from Norfolk Southern: I-Team",
                     "Moreno asks it to restore reliable service at two Ohio facilities.")
        b = self.rss("bellevue-gazette-rail", "Sen. Moreno presses Norfolk Southern CEO over Ohio freight rail delays")
        for item in (a,b):
            self.assertTrue(watcher.label_item(item, self.cfg)[2].startswith("REPORTED NEWS"))
        self.assertNotIn("primary_company", a)
        now = datetime(2026, 12, 21, 19, tzinfo=timezone.utc)
        self.assertNotEqual(freshness_verdict(a, 120, at=now), "fresh")

    def test_spanish_operations_and_unrelated_exclusions(self):
        candidate = self.rss("adn-ferromex", "Ferromex reanuda el servicio ferroviario en Ciudad Juárez")
        self.assertEqual(watcher.label_item(candidate, self.cfg)[1], "Ferromex")
        self.assertIsNone(watcher.label_item(self.rss("adn-ferromex", "Nuevo programa escolar en Ciudad Juárez"), self.cfg))
        self.assertIsNone(watcher.label_item(self.rss("adn-ferromex", "Ferromex comparte fotos del tren de la salud"), self.cfg))
        self.assertIsNone(watcher.label_item(self.rss("fox8-iteam-rail", "Factories announce layoffs in Ohio"), self.cfg))
        article = self.collect("el-imparcial-ferromex", """
        <a href="/frivolous/2026/12/18/unrelated-homepage-story/">Unrelated link</a>
        <h2 class="ei-result-item-heading"><a href="/son/nogales/2026/09/04/ferromex/">
        Descarrilamiento del tren de Ferromex en Naco, Sonora</a></h2>""")[0]
        self.assertEqual(watcher.label_item(article, self.cfg)[0], "P1")
