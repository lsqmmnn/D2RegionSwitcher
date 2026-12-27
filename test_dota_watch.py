import unittest
from dota_watch import DotaWatch
class WatchTest(unittest.TestCase):
    def test_other_game_never_arms(self):
        w=DotaWatch(); self.assertFalse(any(w.update(False,True,t) for t in range(0,700,5)))
    def test_unowned_never_arms(self):
        w=DotaWatch(); w.update(True,False,0)
        self.assertFalse(any(w.update(False,True,t) for t in range(5,700,5)))
    def test_dota_exit_grace_once(self):
        w=DotaWatch();w.update(True,True,0)
        self.assertEqual([t for t in range(5,700,5) if w.update(False,True,t)],[305])
    def test_resume_cancels(self):
        w=DotaWatch();w.update(True,True,0)
        for t in range(5,100,5):self.assertFalse(w.update(False,True,t))
        w.update(True,True,100)
        self.assertEqual([t for t in range(105,700,5) if w.update(False,True,t)],[405])
    def test_gaps_and_disabled_cancel(self):
        for event,enabled,t in [(None,True,5),(False,False,5),(False,True,50)]:
            w=DotaWatch();w.update(True,True,0);w.update(event,enabled,t)
            self.assertFalse(any(w.update(False,True,x) for x in range(t+5,t+400,5)))
