"""Fail-closed authorization of existing local integration only."""
import ctypes,os,socket,struct,threading,urllib.parse,urllib.request,re,json
from ctypes import wintypes as w
from pathlib import Path
ALLOWED={8080:"steam",19222:"leigod"}
consent=threading.Event()
def allowed(): return consent.is_set()
def allow(): consent.set()
class D4(ctypes.Structure):
    _fields_=[("state",w.DWORD),("local",w.DWORD),("port",w.DWORD),("remote",w.DWORD),("remoteport",w.DWORD),("pid",w.DWORD)]
class D6(ctypes.Structure):
    _fields_=[("local",ctypes.c_ubyte*16),("scope",w.DWORD),("port",w.DWORD),("remote",ctypes.c_ubyte*16),("rscope",w.DWORD),("remoteport",w.DWORD),("state",w.DWORD),("pid",w.DWORD)]
def listeners():
    api=ctypes.WinDLL("iphlpapi",use_last_error=True).GetExtendedTcpTable
    api.argtypes=[ctypes.c_void_p,ctypes.POINTER(w.DWORD),w.BOOL,w.ULONG,w.ULONG,w.ULONG]
    api.restype=w.DWORD
    result=[]
    for af,T in [(socket.AF_INET,D4),(socket.AF_INET6,D6)]:
        size=w.DWORD(0)
        if api(None,ctypes.byref(size),False,af,3,0) not in (0,122):raise RuntimeError('listener lookup failed')
        if not 4<=size.value<=64*1024*1024:raise RuntimeError('listener table invalid')
        buf=ctypes.create_string_buffer(size.value)
        if api(buf,ctypes.byref(size),False,af,3,0)!=0:raise RuntimeError('listener lookup failed')
        n=struct.unpack_from("<I",buf)[0]
        if 4+n*ctypes.sizeof(T)>size.value:raise RuntimeError('listener table invalid')
        for i in range(n):
            row=T.from_buffer_copy(buf,4+i*ctypes.sizeof(T))
            if row.state!=2:continue
            ip=socket.inet_ntop(af,struct.pack("<I",row.local) if af==socket.AF_INET else bytes(row.local))
            port=socket.ntohs(row.port&65535)
            if port in ALLOWED:result.append((ip,port,int(row.pid)))
    return result
def process_path(pid):
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];k.OpenProcess.restype=w.HANDLE
    k.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,ctypes.POINTER(w.DWORD)]
    k.QueryFullProcessImageNameW.restype=w.BOOL
    k.CloseHandle.argtypes=[w.HANDLE]
    h=k.OpenProcess(0x1000,False,pid)
    if not h:return None
    try:
        b=ctypes.create_unicode_buffer(32768);n=w.DWORD(len(b))
        return Path(b.value).resolve() if k.QueryFullProcessImageNameW(h,0,b,ctypes.byref(n)) else None
    finally:k.CloseHandle(h)
def expected_identity(port,path):
    if not path:return False
    path=Path(path).resolve()
    if port==8080:
        import core
        root=core.find_steam_path()
        if not root:return False
        root=Path(root).resolve()
        return path.name.casefold() in ("steam.exe","steamwebhelper.exe") and path.is_relative_to(root)
    if port==19222:
        import leigod
        expected=leigod.exe_path()
        return bool(expected and path==Path(expected).resolve())
    return False
def check_owner(port,host="127.0.0.1",table=listeners,path_for=process_path,identity=expected_identity):
    if not allowed() or host!="127.0.0.1" or port not in ALLOWED:raise RuntimeError("endpoint not approved")
    rows=[r for r in table() if r[1]==port]
    if not rows or not any(r[0]=="127.0.0.1" for r in rows) or any(r[0] not in ("127.0.0.1","::1") for r in rows):raise RuntimeError("endpoint is not loopback-only")
    pids={r[2] for r in rows}
    if len(pids)!=1:raise RuntimeError("endpoint ambiguous")
    pid=pids.pop()
    if not identity(port,path_for(pid)):raise RuntimeError("endpoint does not match installed client")
    return pid
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise RuntimeError("redirect denied")
def validate_url(url, scheme="ws"):
    u=urllib.parse.urlsplit(url)
    if u.scheme!=scheme or u.hostname!="127.0.0.1" or u.port not in ALLOWED or u.username or u.password or u.query or u.fragment:
        raise RuntimeError("unapproved endpoint address")
    if scheme=="ws":
        if not re.fullmatch(r"/devtools/(?:page|browser)/[A-Za-z0-9_-]{1,200}",u.path):raise RuntimeError("unexpected target path")
    elif u.path not in ("/json","/json/list"):raise RuntimeError("unexpected metadata path")
    return u
def read_json(url,timeout):
    u=validate_url(url,"http");pid=check_owner(u.port,u.hostname)
    o=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect)
    with o.open(url,timeout=timeout) as resp:
        if resp.geturl()!=url:raise RuntimeError("redirect denied")
        raw=resp.read(2*1024*1024+1)
    if len(raw)>2*1024*1024 or check_owner(u.port,u.hostname)!=pid:raise RuntimeError("endpoint changed")
    return json.loads(raw.decode("utf-8"))
def verify_window(hwnd):
    if not allowed() or not hwnd:return False
    pid=w.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
    return expected_identity(19222,process_path(pid.value))
# Marker ownership is in-memory, only for the exact empty file created this session.
markers={}
def mark(path):
    if not allowed():return False
    path=Path(path)
    try:
        with path.open("xb"):pass
        info=path.stat()
        markers[path]=(info.st_dev,info.st_ino,info.st_mtime_ns,info.st_size)
        return True
    except FileExistsError:return path.is_file()
    except OSError:return False
def cleanup():
    for path,original in tuple(markers.items()):
        try:
            i=path.stat()
            if (i.st_dev,i.st_ino,i.st_mtime_ns,i.st_size)==original and i.st_size==0 and not path.is_symlink():path.unlink()
        except OSError:pass
        finally:markers.pop(path,None)
    consent.clear()
