import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import build
finally:
    sys.path.pop(0)

VERIFIER = ROOT / "scripts/verify_release.py"


class VerifyReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="release verifier ")
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        with patch.object(build, "DIST", self.directory):
            self.release = build.build()
        with zipfile.ZipFile(self.release) as bundle:
            self.members = {name: bundle.read(name) for name in bundle.namelist()}
        self.fixture = self.directory / "fixture ZIP.zip"

    def run_verifier(self, path, *args):
        return subprocess.run(
            [sys.executable, str(VERIFIER), str(path), *args],
            cwd=self.directory,
            capture_output=True,
            text=True,
        )

    def assert_invalid(self, result, detail):
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(detail, result.stderr)
        self.assertNotIn("Verified release", result.stdout)

    def test_real_build_with_and_without_trusted_digest(self):
        original = self.release.read_bytes()
        unicode_path = self.directory / "café release.zip"
        unicode_path.write_bytes(original)
        digest = hashlib.sha256(original).hexdigest()
        result = self.run_verifier(unicode_path, "--expect", digest.upper())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(digest, result.stdout)
        self.assertNotIn("internal consistency only", result.stdout)
        result = self.run_verifier(unicode_path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("internal consistency only", result.stdout)
        self.assertEqual(unicode_path.read_bytes(), original)

    def test_wrong_digest(self):
        self.assert_invalid(self.run_verifier(self.release, "--expect", "0" * 64), "Archive SHA-256")

    def test_tampered_payload_with_valid_zip_crc(self):
        self.members["README.txt"] = b"Different contents"
        build.archive(self.fixture, self.members)
        self.assert_invalid(self.run_verifier(self.fixture), "mismatch: README.txt")

    def test_unexpected_missing_and_duplicate_entries(self):
        for change in ("unexpected", "missing", "duplicate"):
            with self.subTest(change=change):
                members = self.members.copy()
                if change == "unexpected":
                    members["extra.txt"] = b"Unexpected"
                if change == "missing":
                    del members["releasecheck.cmd"]
                build.archive(self.fixture, members)
                if change == "duplicate":
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", UserWarning)
                        with zipfile.ZipFile(self.fixture, "a") as bundle:
                            bundle.writestr("README.txt", members["README.txt"])
                self.assert_invalid(self.run_verifier(self.fixture), "missing, unexpected, or duplicate files")

    def test_malformed_manifest(self):
        self.members["SHA256SUMS.txt"] = b"x" + self.members["SHA256SUMS.txt"][1:]
        build.archive(self.fixture, self.members)
        self.assert_invalid(self.run_verifier(self.fixture), "invalid checksum line")

    def test_compressed_inventory_not_accepted(self):
        with zipfile.ZipFile(self.fixture, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for name, content in self.members.items():
                bundle.writestr(name, content)
        self.assert_invalid(self.run_verifier(self.fixture), "uncompressed and unencrypted")

    def test_corrupt_zip_missing_path_and_invalid_digest(self):
        self.fixture.write_bytes(b"Not a ZIP")
        self.assert_invalid(self.run_verifier(self.fixture), "not a zip file")
        result = self.run_verifier(self.directory / "missing.zip")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Cannot read the archive", result.stderr)
        result = self.run_verifier(self.release, "--expect", "not-a-digest")
        self.assertEqual(result.returncode, 2)
        self.assertIn("64-character", result.stderr)


if __name__ == "__main__":
    unittest.main()
