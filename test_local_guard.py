import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
import local_guard as g
import leigod_cdp as l
import steam_cef as s
class TestGuard(unittest.TestCase):
    def setUp(self):g.cleanup()
    def tearDown(self):g.cleanup()
    def owner(self,rows,ok=True,port=8080):
        return g.check_owner(port,table=lambda:rows,path_for=lambda p:Path("C:/Fixture/steam.exe"),identity=lambda p,x:ok)
    def test_default_deny(self):
        with self.assertRaises(RuntimeError):self.owner([("127.0.0.1",8080,1)])
    def test_confirmed(self):
        g.allow();self.assertEqual(self.owner([("127.0.0.1",8080,5),("::1",8080,5)]),5)
    def test_nonloopback(self):
        g.allow()
        for ip in ("0.0.0.0","192.168.1.1","::"):
            with self.assertRaises(RuntimeError):self.owner([("127.0.0.1",8080,1),(ip,8080,1)])
    def test_wrong_owner(self):
        g.allow()
        with self.assertRaises(RuntimeError):self.owner([("127.0.0.1",8080,1)],False)
        with self.assertRaises(RuntimeError):self.owner([("127.0.0.1",8080,1),("::1",8080,2)])
    def test_url(self):
        u=g.validate_url("ws://127.0.0.1:8080/devtools/page/example");self.assertEqual(u.port,8080)
        for x in ["ws://example.com:8080/devtools/page/example","ws://127.0.0.1:8081/devtools/page/example","ws://127.0.0.1:8080/other","ws://127.0.0.1:8080/devtools/page/a?b","ws://user@127.0.0.1:8080/devtools/page/a"]:
            with self.assertRaises(RuntimeError):g.validate_url(x)
    def test_marker_lifecycle(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as d:
            a=Path(d)/"owned";b=Path(d)/"existing";c=Path(d)/"changed";b.touch()
            self.assertFalse(g.mark(a));g.allow()
            self.assertTrue(g.mark(a));self.assertTrue(g.mark(b));self.assertTrue(g.mark(c));c.write_text("user changed")
            g.cleanup();self.assertFalse(a.exists());self.assertTrue(b.exists());self.assertTrue(c.exists())
    def test_no_launch_without_permission(self):
        with self.assertRaises(l.CDPUnavailable):l.cdp_launch_args()
    def test_no_non_dota(self):
        with self.assertRaises(s.SteamCEFUnavailable):s.read_launch_options(appid=123)
    def test_unknown_page_and_ambiguity(self):
        base={"type":"page","title":"unrelated","webSocketDebuggerUrl":"unused"}
        with patch.object(l,"fetch_targets",return_value=[base]):
            with self.assertRaises(l.CDPUnavailable):l.find_page_target()
        matched={**base,"title":"雷神"}
        with patch.object(l,"fetch_targets",return_value=[matched,matched]):
            with self.assertRaises(l.CDPUnavailable):l.find_page_target()
