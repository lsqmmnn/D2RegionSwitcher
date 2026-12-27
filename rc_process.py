"""Name-only, Unicode process snapshot. Errors are unknown, never treated as an exit."""
import ctypes
from ctypes import wintypes
class E(ctypes.Structure):
    _fields_=[("size",wintypes.DWORD),("usage",wintypes.DWORD),("pid",wintypes.DWORD),("heap",ctypes.c_size_t),("module",wintypes.DWORD),("threads",wintypes.DWORD),("parent",wintypes.DWORD),("priority",wintypes.LONG),("flags",wintypes.DWORD),("exe",wintypes.WCHAR*260)]
def snapshot():
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    make=k.CreateToolhelp32Snapshot; make.argtypes=[wintypes.DWORD,wintypes.DWORD]; make.restype=wintypes.HANDLE
    close=k.CloseHandle; close.argtypes=[wintypes.HANDLE]
    first=k.Process32FirstW; nxt=k.Process32NextW
    for f in (first,nxt): f.argtypes=[wintypes.HANDLE,ctypes.POINTER(E)];f.restype=wintypes.BOOL
    h=make(2,0)
    if h in (None,ctypes.c_void_p(-1).value): return None
    try:
        entry=E(); entry.size=ctypes.sizeof(E)
        if not first(h,ctypes.byref(entry)): return None
        out=set()
        while True:
            out.add(entry.exe.casefold())
            if not nxt(h,ctypes.byref(entry)):
                return out if ctypes.get_last_error()==18 else None
    finally: close(h)
