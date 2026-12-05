"""Check a releasecheck ZIP without extracting it or executing its contents."""
import argparse
import hashlib
import hmac
from pathlib import Path
import re
import sys
import zipfile


PAYLOAD = frozenset({
    "releasecheck.pyz",
    "releasecheck.cmd",
    "README.txt",
    "LICENSE.txt",
    "THIRD_PARTY_NOTICES.txt",
})
MANIFEST = "SHA256SUMS.txt"
MANIFEST_SIZE = sum(64 + 2 + len(name) + 1 for name in PAYLOAD)


class VerificationError(Exception):
    """The input is not a complete, internally consistent kit release."""


def verify(path, expected=None):
    with path.open("rb") as archive:
        digest = hashlib.file_digest(archive, "sha256").hexdigest()
        if expected and not hmac.compare_digest(digest, expected):
            raise VerificationError("Archive SHA-256 does not match the expected digest.")
        archive.seek(0)
        with zipfile.ZipFile(archive) as bundle:
            entries = bundle.infolist()
            if len(entries) != len(PAYLOAD) + 1 or {e.orig_filename for e in entries} != PAYLOAD | {MANIFEST}:
                raise VerificationError("Archive contains missing, unexpected, or duplicate files.")
            if any(e.compress_type != zipfile.ZIP_STORED or e.flag_bits & 1 for e in entries):
                raise VerificationError("Archive entries must be uncompressed and unencrypted.")
            if bundle.getinfo(MANIFEST).file_size != MANIFEST_SIZE:
                raise VerificationError("Manifest has the wrong size for this release format.")
            raw = bundle.read(MANIFEST)
            manifest = {}
            for line in raw.splitlines(keepends=True):
                match = re.fullmatch(rb"([0-9a-f]{64})  ([a-zA-Z0-9_.-]+)\n", line)
                if not match:
                    raise VerificationError("Manifest has an invalid checksum line.")
                checksum, name = (value.decode("ascii") for value in match.groups())
                if name not in PAYLOAD or name in manifest:
                    raise VerificationError("Manifest has an unexpected or duplicate filename.")
                manifest[name] = checksum
            if set(manifest) != PAYLOAD:
                raise VerificationError("Manifest is missing payload checksums.")
            for name, expected_member in sorted(manifest.items()):
                with bundle.open(name) as member:
                    actual = hashlib.file_digest(member, "sha256").hexdigest()
                if not hmac.compare_digest(actual, expected_member):
                    raise VerificationError(f"Payload SHA-256 mismatch: {name}")
    return digest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="path to the releasecheck distribution ZIP")
    parser.add_argument("--expect", help="64-character archive SHA-256 from a trusted source")
    args = parser.parse_args(argv)
    if args.expect is not None and not re.fullmatch(r"[0-9a-fA-F]{64}", args.expect):
        parser.error("--expect must be a 64-character SHA-256 hexadecimal digest")
    try:
        digest = verify(args.archive, args.expect.lower() if args.expect else None)
    except (VerificationError, zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:
        print(f"Verification failed: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Cannot read the archive: {exc}", file=sys.stderr)
        return 2
    print(f"Verified release inventory and payload checksums. Archive SHA-256: {digest}")
    if args.expect is None:
        print("No independent digest supplied; internal consistency only.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
