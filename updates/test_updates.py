import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from updates import (UpdateError, UpdateUnavailable, MANIFEST_URL, BASE,
                     _stage, check_and_stage, parse_manifest, NoRedirect)
BODY = b"mock-new-executable-not-a-real-program"
PIN = "a" * 64
def manifest(**changes):
    data = dict(schema=1, product="D2RegionSwitcher", version="1.1.0",
                size=len(BODY), sha256=hashlib.sha256(BODY).hexdigest())
    data.update(changes)
    return json.dumps(data).encode()

class Tests(unittest.TestCase):
    def run_stage(self, root, *, raw=None, payload=BODY, reject=False):
        requests = []
        checks = []
        def open_mock(url):
            requests.append(url)
            self.assertIn(url, [MANIFEST_URL, BASE + "1.1.0/D2RegionSwitcher.exe"])
            return io.BytesIO(manifest() if raw is None else raw) if url == MANIFEST_URL else io.BytesIO(payload)
        def verify_mock(path, release, pins):
            checks.append((path, release, pins))
            self.assertEqual(path.read_bytes(), BODY)
            self.assertEqual(pins, {PIN})
            if reject:
                raise UpdateError("Invalid signature")
        result = _stage("1.0.1", root, (PIN,), open_mock, verify_mock)
        self.assertEqual(len(requests), 2)
        self.assertEqual(len(checks), 1)
        return result

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "existing.exe").write_bytes(b"old release")
    def assertOldUnchanged(self):
        self.assertEqual((self.root / "existing.exe").read_bytes(), b"old release")
        self.assertEqual(list(self.root.iterdir()), [self.root / "existing.exe"])
    def test_success_new_path_and_old_bytes_preserved(self):
        final = self.run_stage(self.root)
        self.assertEqual(final.read_bytes(), BODY)
        self.assertEqual((self.root / "existing.exe").read_bytes(), b"old release")
        self.assertEqual(final.name, "D2RegionSwitcher.exe")
    def test_multiple_downloads_do_not_overwrite(self):
        a, b = self.run_stage(self.root), self.run_stage(self.root)
        self.assertNotEqual(a, b)
        self.assertEqual(a.read_bytes(), BODY)
    def test_unsigned_rejected(self):
        with self.assertRaises(UpdateError):
            self.run_stage(self.root, reject=True)
        self.assertOldUnchanged()
    def test_truncated_rejected(self):
        with self.assertRaises(UpdateError):
            self.run_stage(self.root, payload=BODY[:-1])
        self.assertOldUnchanged()
    def test_corrupt_rejected(self):
        with self.assertRaises(UpdateError):
            self.run_stage(self.root, payload=b"x"+BODY[1:])
        self.assertOldUnchanged()
    def test_oversize_rejected(self):
        with self.assertRaises(UpdateError):
            self.run_stage(self.root, payload=BODY+b"x")
        self.assertOldUnchanged()
    def test_equal_version(self):
        with self.assertRaises(UpdateUnavailable):
            parse_manifest(manifest(version="1.0.1.0"), "1.0.1")
    def test_downgrade(self):
        with self.assertRaises(UpdateError):
            parse_manifest(manifest(version="1.0.0"), "1.0.1")
    def test_url_injection(self):
        for change in (dict(url="http://bad.example/"), dict(version="../escape"), dict(version="1.1.0/../../../")):
            with self.subTest(change=change), self.assertRaises(UpdateError):
                parse_manifest(manifest(**change), "1.0.1")
    def test_invalid_fields(self):
        for change in (dict(schema=True), dict(product="wrong"), dict(size=True),
                       dict(size=150*1024*1024+1), dict(sha256="abc"), dict(version="1.9999999.0")):
            with self.subTest(change=change), self.assertRaises(UpdateError):
                parse_manifest(manifest(**change), "1.0.1")
    def test_duplicate_field(self):
        with self.assertRaises(UpdateError):
            parse_manifest(b'{"schema":1,'+manifest()[1:], "1.0.1")
    def test_redirect_rejected(self):
        with self.assertRaises(UpdateError):
            NoRedirect().redirect_request(None, None, 302, None, None, "http://other.example")
    def test_unconfigured_release_fails_closed(self):
        with self.assertRaises(UpdateUnavailable):
            check_and_stage("1.0.1", self.root)
        self.assertOldUnchanged()
    def test_manifest_size(self):
        with self.assertRaises(UpdateError):
            parse_manifest(b"x"*16385, "1.0.1")
    def test_first_failure_before_directory(self):
        target = self.root / "not-created"
        with self.assertRaises(UpdateError):
            self.run_stage(target, raw=b"not JSON")
        self.assertFalse(target.exists())

if __name__ == "__main__":
    unittest.main()

