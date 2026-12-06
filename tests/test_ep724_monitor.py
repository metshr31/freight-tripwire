import unittest
from datetime import date, timedelta
import ep724_monitor as e

class EP724Tests(unittest.TestCase):
    def test_intermodal_priority(self):
        day=date(2026,12,4)
        k="BNSF|average_train_speed|Intermodal"
        h={(day-timedelta(days=7)).isoformat():{k:30},day.isoformat():{k:27}}
        a=e.analyze(h,day)
        self.assertEqual(len(a["BNSF"]["direct"]),1)
        self.assertIn("-10.0%",a["BNSF"]["direct"][0][1])
    def test_small_change_suppressed(self):
        day=date(2026,12,4)
        k="BNSF|average_trains_holding_crew|Intermodal"
        self.assertEqual(e.analyze({(day-timedelta(days=7)).isoformat():{k:0.1},day.isoformat():{k:0.3}},day),{})
    def test_carload_context_not_intermodal(self):
        day=date(2026,12,4)
        k="UP|average_train_speed|Manifest"
        a=e.analyze({(day-timedelta(days=7)).isoformat():{k:25},day.isoformat():{k:20}},day)
        self.assertEqual(a["UP"]["direct"],[])
        self.assertEqual(len(a["UP"]["context"]),1)
    def test_missing_critical_data_rejected(self):
        with self.assertRaises(ValueError): e.parse([],date(2026,12,4))
    def test_parse_all_six(self):
        day=date(2026,12,4)
        rows=[{e.DATE:day.isoformat(),"railroad_mark":r,"measure_name_analytics":"average_train_speed","sub_measure_analytics":"Intermodal","fact_value_analytics":30} for r in e.RAILS]
        self.assertEqual(len(e.parse(rows,day)),6)
        with self.assertRaises(ValueError): e.parse(rows+[rows[0]],day)

if __name__=="__main__":
    unittest.main()
