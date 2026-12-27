import unittest,tempfile
from pathlib import Path
from rc_startup import command,inspect,toggle
class Fake:
    def __init__(self,v=None,off=False): self.v=v;self.off=off
    def read(self):return self.v
    def is_disabled(self):return self.off
    def write(self,v):self.v=v
class LoginTests(unittest.TestCase):
    def test_absent(self): self.assertEqual(inspect(Fake(),"new").reason,"not_registered")
    def test_stale(self): self.assertEqual(inspect(Fake("old"),"new").reason,"path_mismatch")
    def test_windows_disable_not_overridden(self):
        f=Fake("new",True); self.assertEqual(toggle(f,"new",True).reason,"disabled_by_windows"); self.assertTrue(f.off)
    def test_verified_enable_disable(self):
        f=Fake();self.assertTrue(toggle(f,"new",True).active);self.assertEqual(toggle(f,"new",False).reason,"not_registered")
    def test_no_false_success_on_blocked_write(self):
        f=Fake();f.write=lambda v:None;self.assertFalse(toggle(f,"new",True).active)
    def test_spaces_and_missing(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as d:
            exe=Path(d)/"space path.exe";exe.touch()
            self.assertEqual(command(exe),f'"{exe.resolve()}" --silent')
            with self.assertRaises(ValueError):command(exe.parent/"absent.exe")
