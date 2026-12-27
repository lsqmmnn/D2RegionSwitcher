"""User-scoped, opt-in login entry; never elevate or override Windows StartupApproved."""
from dataclasses import dataclass
from pathlib import Path
import os,sys,winreg

@dataclass(frozen=True)
class Status:
    active: bool
    reason: str

class RunEntry:
    key=r"Software\Microsoft\Windows\CurrentVersion\Run"
    status_key=r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
    def __init__(self, name): self.name=name
    def _get(self,key):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key) as k: return winreg.QueryValueEx(k,self.name)[0]
        except FileNotFoundError: return None
    def read(self): return self._get(self.key)
    def is_disabled(self):
        flag=self._get(self.status_key)
        return isinstance(flag,bytes) and bool(flag) and flag[0] not in (0x02,0x06)
    def write(self,value):
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,self.key,0,winreg.KEY_SET_VALUE) as k:
            if value is None:
                try: winreg.DeleteValue(k,self.name)
                except FileNotFoundError: pass
            else: winreg.SetValueEx(k,self.name,0,winreg.REG_SZ,value)

def command(*paths):
    for p in paths:
        if not Path(p).is_absolute() or '"' in str(p) or not Path(p).is_file(): raise ValueError('invalid launch target')
    c=' '.join('"'+str(Path(p).resolve())+'"' for p in paths)+' --silent'
    if len(c)>260: raise ValueError('Windows Run command too long')
    return c

def launch_cmd():
    if getattr(sys,"frozen",False): return command(sys.executable)
    py=Path(sys.executable).with_name("pythonw.exe")
    return command(py if py.is_file() else sys.executable, Path(__file__).with_name("main.py"))

def inspect(store,expected):
    value=store.read()
    if not value: return Status(False,'not_registered')
    if value.casefold()!=expected.casefold(): return Status(False,'path_mismatch')
    if store.is_disabled(): return Status(False,'disabled_by_windows')
    return Status(True,'ready')

def toggle(store,expected,on):
    if on and store.is_disabled(): return Status(False,'disabled_by_windows')
    store.write(expected if on else None)
    result=inspect(store,expected)
    return result
