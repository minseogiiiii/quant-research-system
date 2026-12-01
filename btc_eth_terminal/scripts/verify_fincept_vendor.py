"""Verify the exact isolated Fincept source without importing vendor code."""

import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VENDOR = Path("btc_eth_terminal/vendor/fincept")
MANIFEST_BLOB = "9e65c0e404438bada8ff40a2563fcd43443efdd9"
UPSTREAM_COMMIT = "914134de5fd227fe66969c4591ac9ca7e461cdf4"


def git_blob(data: bytes) -> str:
    return hashlib.sha1(
        b"blob " + str(len(data)).encode() + b"\0" + data
    ).hexdigest()


def verify(root: Path, *, require_tracked: bool = False) -> dict[str, str]:
    vendor = root / VENDOR
    manifest_path = vendor / "UPSTREAM.json"
    for path in (root / "btc_eth_terminal", vendor.parent, vendor, manifest_path):
        if path.is_symlink():
            raise ValueError("VENDOR_SYMLINK")
    manifest_bytes = manifest_path.read_bytes()
    if git_blob(manifest_bytes) != MANIFEST_BLOB:
        raise ValueError("VENDOR_MANIFEST_PIN_MISMATCH")
    manifest = json.loads(manifest_bytes)
    if manifest["commit"] != UPSTREAM_COMMIT or len(manifest["files"]) != 7:
        raise ValueError("VENDOR_CONTRACT_MISMATCH")
    expected = {manifest_path}
    digests = {}
    for entry in manifest["files"]:
        rel = Path(entry["local"])
        if not rel.is_relative_to(VENDOR) or ".." in rel.parts:
            raise ValueError("VENDOR_PATH_INVALID")
        path = root / rel
        if path in expected or path.is_symlink() or not path.is_file():
            raise ValueError("VENDOR_FILE_INVALID")
        data = path.read_bytes()
        if git_blob(data) != entry["git_blob"]:
            raise ValueError("UPSTREAM_PIN_MISMATCH: " + str(rel))
        expected.add(path)
        digests[str(rel)] = hashlib.sha256(data).hexdigest()
    actual = set()
    for path in vendor.parent.rglob("*"):
        if path.is_symlink():
            raise ValueError("VENDOR_SYMLINK")
        if path.is_file():
            if path.parent.name == "__pycache__" and path.suffix == ".pyc":
                continue
            actual.add(path)
        elif not path.is_dir():
            raise ValueError("VENDOR_SPECIAL_FILE")
    if actual != expected:
        raise ValueError("VENDOR_FILE_SET_MISMATCH")
    if require_tracked:
        tracked = subprocess.check_output(
            ["git", "ls-files", "-z", "--", "btc_eth_terminal/vendor"], cwd=root
        ).decode().split("\0")
        if set(filter(None, tracked)) != {
            p.relative_to(root).as_posix() for p in expected
        }:
            raise ValueError("VENDOR_TRACKED_INVENTORY_MISMATCH")
    return digests


if __name__ == "__main__":
    for name, digest in verify(ROOT, require_tracked=True).items():
        print(digest, name)
    print("PASS_FINCEPT_VENDOR_EXACT_BLOBS")
