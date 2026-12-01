"""Run the unmodified q293 sealed-prefix scanner on the D7 synthetic archive."""
import argparse
import hashlib
import json
from pathlib import Path

from q293_b4_diagnostics import manifest_receipt
from q293_epoch_audit import scan


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verify(root):
    archive = root / "archive"
    raw = (archive / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    expected = json.loads((root / "expected.json").read_bytes())
    result = scan(archive, sha(raw), "primary")
    assert manifest["synthetic_fixture"] is True
    assert manifest["ready_for_research"] is False
    assert manifest["complete_sequence_per_connection"] is False
    assert manifest["finished"] is True
    assert result["sealed_messages"] == len(expected) == 5
    assert result["unsealed_entries_excluded"] == 0
    assert result["epochs"][0]["both_books_initialized_and_updated"]
    assert result["epochs"][0]["heartbeat_messages"] == 1
    assert not result["zero_gap_certified"]
    assert manifest_receipt(archive / "manifest.json")["status"] == "MANIFEST_READ"
    found = []
    for entry in manifest["chunks"]:
        with (archive / entry["file"]).open("rb") as stream:
            for line in stream:
                env = json.loads(line)
                seq = json.loads(env["raw_text"])["sequence_num"]
                found.append({"sequence": seq, "sha256": sha(line)})
    assert found == expected
    # Mutate a single manifest field and test independent failure without
    # changing the scanner or altering archived bytes.
    path = archive / "manifest.json"
    manifest["chunks"][0]["raw_text_bytes"] += 1
    altered = json.dumps(manifest).encode()
    path.write_bytes(altered)
    try:
        try:
            scan(archive, sha(altered), "primary")
        except ValueError as exc:
            assert str(exc) == "EPOCH_CHUNK_MISMATCH"
        else:
            raise AssertionError("D7_TAMPER_NOT_REJECTED")
    finally:
        path.write_bytes(raw)
    return {"status": "PASS", "synthetic": True, "market_socket_opened": False,
            "research_admission": False, "five_hour_approved": False,
            "archive_byte_and_ack_parity": True,
            "negative_manifest_metadata_rejected": True, "scan": result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    args.receipt.write_text(json.dumps(verify(args.root), indent=2) + "\n")
