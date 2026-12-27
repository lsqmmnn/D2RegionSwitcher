"""Track ONLY an observed Dota 2 process in an explicitly owned session."""
import time
class DotaWatch:
    def __init__(self): self.reset()
    def reset(self):
        self.seen=False; self.absent=None; self.previous=None
    def update(self, running, enabled, now=None):
        t=time.monotonic() if now is None else now
        if not enabled or running is None:
            self.reset(); return False
        if self.previous is not None and (t-self.previous>30 or t<self.previous): self.reset()
        self.previous=t
        if running:
            self.seen=True; self.absent=None; return False
        if not self.seen:return False
        if self.absent is None:self.absent=t
        if t-self.absent<300:return False
        self.reset()
        return True
