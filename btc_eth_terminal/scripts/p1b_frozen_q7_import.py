"""Import only the frozen Q7 120-second source into existing H13.

No network, credential handling, archive code execution or market-data upload.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import tempfile
from pathlib import Path

from f7_real_attribution_gate import PIN, SOURCE
from h13_native_store import import_archive
from independent_soak_replay import strict_json
from q13_private_fixture_gate import ARCHIVE_SHA256, sha256, verify_zip

MAX_MANIFEST = 1_000_000
MAX_CHUNK = 32_000_000
MAX_TOTAL = 64 * 1024 * 1024


def need(ok, reason):
    if not ok:
        raise ValueError("P1B_" + reason)


def safe_member(z, name, maximum):
    info = z.getinfo(name)
    mode = stat.S_IFMT(info.external_attr >> 16)
    need(
        not info.is_dir() and mode in (0, stat.S_IFREG)
        and 0 < info.file_size <= maximum
        and sum(x.filename == name for x in z.infolist()) == 1,
        "ZIP_MEMBER",
    )
    return info


def extract_source(z, root, prefix, pin, *, fixture=False):
    """Private helper; fixture mode is solely for isolated tests."""
    info = safe_member(z, prefix + "manifest.json", MAX_MANIFEST)
    with z.open(info) as stream:
        raw = stream.read(MAX_MANIFEST + 1)
    need(len(raw) == info.file_size and hashlib.sha256(raw).hexdigest() == pin,
         "MANIFEST_PIN")
    m = strict_json(raw)
    need(
        type(m) is dict
        and m.get("synthetic_fixture", False) is fixture
        and m.get("synthetic_fixture_never_admit", False) is fixture,
        "SOURCE_KIND",
    )
    chunks = m.get("chunks")
    need(type(chunks) is list and 1 <= len(chunks) <= 512, "CHUNK_COUNT")
    names = set()
    total = 0
    for ch in chunks:
        name, size = ch["file"], ch["archived_line_bytes"]
        need(
            type(name) is str
            and re.fullmatch(r"chunks/chunk_\d{5}_conn_\d{3}\.jsonl", name)
            and name not in names and type(size) is int and 0 < size <= MAX_CHUNK,
            "CHUNK_CONTRACT",
        )
        names.add(name)
        total += size
        need(total <= MAX_TOTAL, "TOTAL_BOUND")
        info = safe_member(z, prefix + name, MAX_CHUNK)
        need(info.file_size == size, "CHUNK_SIZE")
    root.mkdir(mode=0o700)
    (root / "chunks").mkdir(mode=0o700)
    (root / "manifest.json").write_bytes(raw)
    for ch in chunks:
        name = ch["file"]
        n = 0
        h = hashlib.sha256()
        with z.open(prefix + name) as src, (root / name).open("xb") as dst:
            while block := src.read(1024 * 1024):
                n += len(block)
                need(n <= ch["archived_line_bytes"], "CHUNK_BOUND")
                h.update(block)
                dst.write(block)
        need(
            n == ch["archived_line_bytes"] and h.hexdigest() == ch["archive_sha256"],
            "CHUNK_HASH",
        )


def run(release, store):
    """Verify fixed package bytes, extract data only, publish via original H13."""
    release, store = Path(release), Path(store)
    need(
        release.is_absolute() and store.is_absolute()
        and release.is_file()
        and not any(p.is_symlink() for p in (release, *release.parents)),
        "LOCAL_PATH",
    )
    before = release.stat()
    with tempfile.TemporaryDirectory(prefix="p1b-private-q7-") as folder:
        raw = Path(folder) / "raw"
        with verify_zip(release) as z:
            extract_source(z, raw, SOURCE, PIN)
        after = release.stat()
        need(
            (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
            and sha256(release) == ARCHIVE_SHA256,
            "PACKAGE_CHANGED",
        )
        receipt = import_archive(store, raw, PIN)
    return {
        "schema": "p1b_frozen_q7_import_v1",
        "release_zip_sha256": ARCHIVE_SHA256,
        "source_manifest_sha256": PIN,
        "source_messages": receipt["source_messages"],
        "dataset_receipt_sha256": receipt["dataset_receipt_sha256"],
        "source_kind": receipt["source_kind"],
        "local_publication_completed": True,
        "original_archive_untouched": True,
        "raw_data_uploaded": False,
        "external_attestation": False,
        "oos_approved": False,
        "alpha_confirmed": False,
        "execution_authorized": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-zip", type=Path, required=True)
    parser.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.release_zip, args.store)
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
