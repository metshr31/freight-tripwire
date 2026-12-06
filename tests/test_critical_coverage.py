import unittest
from watcher import critical_coverage

class CoverageHealthTests(unittest.TestCase):
    def test_redundant_failure_is_not_coverage_loss(self):
        spec={"company":"CSX"}
        sources=[("primary:broken","https://example.com/broken",spec),("primary:good","https://example.com/good",spec)]
        health={"primary:broken":{"failures":4,"quarantined":True},"primary:good":{"seeded":True,"failures":0}}
        self.assertEqual(critical_coverage(sources,health)["CSX"]["status"],"working")
        health["primary:good"]["quarantined"]=True
        self.assertEqual(critical_coverage(sources,health)["CSX"]["status"],"lost")
    def test_new_candidate_is_unverified(self):
        sources=[("discovery:cn","https://example.com",{"company":"Canadian National","discovery_category":"official"})]
        self.assertEqual(critical_coverage(sources,{})["Canadian National"]["status"],"unverified")
    def test_stb_filings_and_decisions_distinct(self):
        sources=[("official:a","https://example.com/filings/",True),("official:b","https://example.com/decisions/",True)]
        health={"official:a":{"seeded":True},"official:b":{"failures":3}}
        result=critical_coverage(sources,health)
        self.assertEqual(result["STB filings"]["status"],"working")
        self.assertEqual(result["STB decisions"]["status"],"lost")

if __name__=="__main__":
    unittest.main()
