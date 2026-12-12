import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from qnx_deadline_lens import Event, parse_csv, parse_slog, parse_text, analyze, find_inversions, render_html

CSV = """timestamp_ns,thread,priority,event,resource,period_us,deadline_us
0,sensor,40,release,,10000,8000
2000000,sensor,40,finish,,10000,8000
10000000,sensor,40,release,,10000,8000
19000000,sensor,40,finish,,10000,8000
20500000,sensor,40,release,,10000,8000
22500000,sensor,40,finish,,10000,8000
"""
class TestParse(unittest.TestCase):
    def test_csv(self):
        ev = parse_csv(CSV); self.assertEqual(len(ev),6); self.assertEqual(ev[0].thread,"sensor")
    def test_csv_us_column(self):
        ev = parse_csv("timestamp_us,thread,priority,event\n1500,a,10,release\n")
        self.assertEqual(ev[0].t_ns,1_500_000)
    def test_slog_kv(self):
        ev = parse_slog("Dec 12 08:00:01.010000 sensor[101:1] prio=40 event=release period_us=10000 deadline_us=8000\n")
        self.assertEqual(ev[0].thread,"sensor"); self.assertEqual(ev[0].t_ns % 10**9, 10_000_000)
    def test_slog_t_ns_exact(self):
        ev = parse_slog("x t_ns=123456789 thread=ctrl prio=30 event=finish\n")
        self.assertEqual((ev[0].t_ns,ev[0].kind),(123456789,"finish"))
    def test_autodetect_and_junk(self):
        self.assertEqual(len(parse_text(CSV)),6)
        self.assertEqual(parse_text("random noise\nno events here\n"),[])
    def test_aliases(self):
        ev = parse_csv("timestamp_ns,thread,priority,event\n0,a,10,wakeup\n1000,a,10,done\n")
        self.assertEqual([e.kind for e in ev],["release","finish"])

class TestAnalyze(unittest.TestCase):
    def setUp(self): self.r = analyze(parse_csv(CSV)); self.t = self.r["threads"][0]
    def test_jitter(self):  # periods 10000, 10500
        self.assertEqual(self.t["jitter_us"],500.0); self.assertEqual(self.t["max_deviation_us"],500.0)
    def test_worst_latency_and_miss(self):
        self.assertEqual(self.t["latency_worst_us"],9000.0)
        self.assertEqual(self.r["total_misses"],1); self.assertEqual(self.t["misses"][0]["over_us"],1000.0)
    def test_no_miss_when_deadline_generous(self):
        ev=[Event(0,"a","release",10,period_us=1000),Event(500_000,"a","finish",10)]
        self.assertEqual(analyze(ev,default_deadline_us=1000)["total_misses"],0)
    def test_fifo_pairing(self):
        ev=[Event(0,"a","release",10),Event(10_000_000,"a","release",10),
            Event(12_000_000,"a","finish",10),Event(13_000_000,"a","finish",10)]
        self.assertEqual(analyze(ev)["threads"][0]["latency_worst_us"],12000.0)
    def test_empty(self): self.assertEqual(analyze([])["events"],0)

class TestInversion(unittest.TestCase):
    def test_detected(self):
        ev=[Event(0,"logger","lock_acquire",10,"bus"),Event(1_000_000,"sensor","lock_wait",40,"bus"),
            Event(9_000_000,"logger","lock_release",10,"bus")]
        inv=find_inversions(ev); self.assertEqual(len(inv),1)
        self.assertEqual((inv[0]["holder"],inv[0]["waiter"],inv[0]["blocked_us"]),("logger","sensor",8000.0))
    def test_no_inversion_when_holder_higher(self):
        ev=[Event(0,"sensor","lock_acquire",40,"bus"),Event(1_000_000,"logger","lock_wait",10,"bus"),
            Event(9_000_000,"sensor","lock_release",40,"bus")]
        self.assertEqual(find_inversions(ev),[])
    def test_html_self_contained(self):
        h=render_html(analyze(parse_csv(CSV)),synthetic=True)
        self.assertIn("<svg",h); self.assertIn("SYNTHETIC",h); self.assertNotIn("http://",h); self.assertNotIn("https://",h)

if __name__=="__main__": unittest.main()
