"""Staged Windows update. Never starts, replaces, or elevates any executable."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import tempfile
import urllib.request
from dataclasses import dataclass

ORIGIN = "https://chikeai.cn"
BASE = ORIGIN + "/downloads/d2region/"
MANIFEST_URL = BASE + "latest.json"
SIGNER_SHA256_PINS = ()   # MUST be compiled in at release. Never read from manifest.
MAX_PACKAGE = 150 * 1024 * 1024
TIMEOUT = 30
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}(?:\.(?:0|[1-9][0-9]{0,4}))?")
HEX64 = re.compile(r"[0-9a-f]{64}")

class UpdateError(RuntimeError):
    pass

class UpdateUnavailable(UpdateError):
    pass

@dataclass(frozen=True)
class Release:
    version: str
    sha256: str
    size: int

    @property
    def url(self):
        return BASE + self.version + "/D2RegionSwitcher.exe"

def version_tuple(value):
    if not isinstance(value, str) or VERSION.fullmatch(value) is None:
        raise UpdateError("Invalid version")
    parts = tuple(map(int, value.split(".")))
    if any(p > 65535 for p in parts):
        raise UpdateError("Version component out of range")
    return parts + (0,) * (4 - len(parts))

def parse_manifest(raw, current_version):
    if len(raw) > 16384:
        raise UpdateError("Manifest too large")
    def unique_pairs(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                raise UpdateError("Duplicate manifest key")
            data[key] = value
        return data
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs)
        if set(data) != {"schema", "product", "version", "sha256", "size"}:
            raise ValueError
        if type(data["schema"]) is not int or data["schema"] != 1 or data["product"] != "D2RegionSwitcher":
            raise ValueError
        if type(data["size"]) is not int or not 0 < data["size"] <= MAX_PACKAGE:
            raise ValueError
        if not isinstance(data["sha256"], str) or not HEX64.fullmatch(data["sha256"]):
            raise ValueError
        candidate = version_tuple(data["version"])
        current = version_tuple(current_version)
    except (UnicodeError, KeyError, TypeError, ValueError, RecursionError) as e:
        raise UpdateError("Malformed update manifest") from e
    if candidate == current:
        raise UpdateUnavailable("Already current")
    if candidate < current:
        raise UpdateError("Downgrade refused")
    return Release(data["version"], data["sha256"], data["size"])

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise UpdateError("HTTP redirect refused")

def _open_https(url):
    # No proxy auto-discovery or redirected origins; normal platform CA validation.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
        NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    response = opener.open(urllib.request.Request(url,
        headers={"User-Agent": "D2RegionSwitcher-Updater/1"}), timeout=TIMEOUT)
    if response.geturl() != url or response.status != 200:
        response.close()
        raise UpdateError("Unexpected update response")
    return response

def _pins(pins):
    if not pins or any(not isinstance(pin, str) or HEX64.fullmatch(pin) is None for pin in pins):
        raise UpdateUnavailable("Release signing identity has not been configured")
    return frozenset(pins)

def _verify_authenticode(path, release, pins):
    """Use Windows native trust validation, then compare leaf cert DER SHA256.
    Version data and internal filename are checked from the signed image.
    A test seam exists only in the lower-level _stage helper."""
    if os.name != "nt":
        raise UpdateError("Windows signature verification required")
    windows = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    shell = windows / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not shell.is_file():
        raise UpdateError("Windows signature verification unavailable")
    cmd = r"""
$ErrorActionPreference = 'Stop'
$p = $env:D2RS_VERIFY_FILE
$s = Microsoft.PowerShell.Security\Get-AuthenticodeSignature -LiteralPath $p
if ($s.Status -ne 'Valid' -or $null -eq $s.SignerCertificate) { exit 2 }
$h = [Security.Cryptography.SHA256]::Create()
try { $pin = ([BitConverter]::ToString($h.ComputeHash($s.SignerCertificate.RawData))).Replace('-', '').ToLowerInvariant() } finally { $h.Dispose() }
$v = [Diagnostics.FileVersionInfo]::GetVersionInfo($p)
@{pin=$pin; fileVersion=("{0}.{1}.{2}.{3}" -f $v.FileMajorPart,$v.FileMinorPart,$v.FileBuildPart,$v.FilePrivatePart); productVersion=("{0}.{1}.{2}.{3}" -f $v.ProductMajorPart,$v.ProductMinorPart,$v.ProductBuildPart,$v.ProductPrivatePart); internalName=$v.InternalName; originalFilename=$v.OriginalFilename} | ConvertTo-Json -Compress
"""
    env = dict(os.environ, D2RS_VERIFY_FILE=str(path.resolve()))
    p = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", cmd],
        env=env, capture_output=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    if p.returncode:
        raise UpdateError("Authenticode signature is not trusted")
    try:
        result = json.loads(p.stdout)
        expected = version_tuple(release.version)
        if result["pin"] not in pins or version_tuple(result["fileVersion"]) != expected or version_tuple(result["productVersion"]) != expected or result["internalName"] != "D2RegionSwitcher" or result["originalFilename"] != "D2RegionSwitcher.exe":
            raise UpdateError("Signed publisher, product or version does not match")
    except (ValueError, TypeError, KeyError) as e:
        raise UpdateError("Invalid Windows signature metadata") from e

def _stage(current_version, staging_root, pins, opener, verifier):
    _pins(pins)
    # Obtain manifest first; no directory created on no-update/failure here.
    with opener(MANIFEST_URL) as response:
        release = parse_manifest(response.read(16385), current_version)
    root = Path(staging_root)
    root.mkdir(parents=True, exist_ok=True)
    # Dedicated unique child; no overwrite or shell execution.
    work = Path(tempfile.mkdtemp(prefix="verified-", dir=root))
    pending = work / "download.exe"
    final = work / "D2RegionSwitcher.exe"
    try:
        h = hashlib.sha256()
        count = 0
        with opener(release.url) as response, pending.open("xb") as f:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                count += len(chunk)
                if count > release.size:
                    raise UpdateError("Package exceeds declared size")
                h.update(chunk)
                f.write(chunk)
            f.flush()
            os.fsync(f.fileno())
        if count != release.size or h.hexdigest() != release.sha256:
            raise UpdateError("Package length or SHA-256 does not match")
        verifier(pending, release, frozenset(pins))
        pending.rename(final)
        return final
    except BaseException:
        pending.unlink(missing_ok=True)
        work.rmdir()
        raise

def check_and_stage(current_version, staging_root):
    """User-triggered operation for a worker thread. Returns verified NEW EXE path.
    Does not execute, replace or delete existing installations. Caller should
    inform user to close the previous copy, keep a backup, and install manually."""
    try:
        return _stage(current_version, staging_root, SIGNER_SHA256_PINS,
                      _open_https, _verify_authenticode)
    except UpdateError:
        raise
    except (OSError, subprocess.SubprocessError) as e:
        raise UpdateError("Update retrieval or verification failed") from e

