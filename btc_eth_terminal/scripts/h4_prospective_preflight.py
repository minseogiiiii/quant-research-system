"""Metadata-only H4 prospectivity gate; not evidence a holdout is unseen."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from h4_cross_session_catalog import MAX_SESSIONS, ROLES, TABLES, canonical, hex64
from independent_soak_replay import strict_json

MAX_JSON = 2 * 1024**2
MAX_SEEN = 8192
MAX_TIME = 2**53 - 1
POLICY_KEYS = {
    "schema",
    "strategy_protocol_sha256",
    "prospective_freeze_ms",
    "reviewed_history_through_ms",
    "inspected_source_manifest_shas",
}
CATALOG_FALSE = (
    "cross_epoch_continuity",
    "holdout_access_history_verified",
    "statistical_independence_claim",
    "oos_approved",
    "alpha_confirmed",
    "execution_authorized",
)


def require(ok, why):
    if not ok:
        raise ValueError("H4_PROSPECTIVE_" + why)


def pin(doc):
    return hashlib.sha256(canonical(doc)).hexdigest()


def millis(v):
    return type(v) is int and 0 < v <= MAX_TIME


def verify_catalog(doc, expected):
    require(type(doc) is dict and hex64(expected), "CATALOG_PIN")
    body = {k: v for k, v in doc.items() if k != "catalog_sha256"}
    require(doc.get("catalog_sha256") == expected == pin(body), "CATALOG_PIN")
    rows, embargo = doc.get("sessions"), doc.get("embargo_ms")
    require(
        doc.get("schema") == "h4_native_cross_session_catalog_v1"
        and doc.get("source_kind") == "ARCHIVE_REPLAY"
        and doc.get("nonoverlapping_source_intervals") is True
        and all(doc.get(k) is False for k in CATALOG_FALSE)
        and type(rows) is list
        and 1 <= len(rows) <= MAX_SESSIONS
        and type(embargo) is int
        and 0 <= embargo <= 86400000,
        "CATALOG_CONTRACT",
    )
    seen, previous = set(), None
    for row in rows:
        require(type(row) is dict, "ROW")
        source, role = row.get("source_manifest_sha256"), row.get("role")
        start, end = row.get("first_receiver_ms"), row.get("last_receiver_ms")
        tables = row.get("table_sha256")
        require(
            hex64(source)
            and source not in seen
            and row.get("epoch") == source + ":0"
            and type(role) is str
            and role in ROLES
            and row.get("source_kind") == "ARCHIVE_REPLAY"
            and millis(start)
            and millis(end)
            and start <= end
            and hex64(row.get("dataset_receipt_sha256"))
            and type(tables) is dict
            and set(tables) == set(TABLES)
            and all(hex64(v) for v in tables.values())
            and type(row.get("source_messages")) is int
            and row["source_messages"] > 0,
            "ROW",
        )
        seen.add(source)
        if previous is not None:
            age = start - previous["last_receiver_ms"]
            prior_role = previous["role"]
            require(
                age > 0
                and ROLES[prior_role] <= ROLES[role]
                and (prior_role == role or age > embargo),
                "BOUNDARY",
            )
        previous = row
    require(
        doc.get("session_count") == len(rows)
        and doc.get("source_messages") == sum(r["source_messages"] for r in rows)
        and doc.get("role_counts")
        == {role: sum(r["role"] == role for r in rows) for role in ROLES},
        "TOTALS",
    )
    return rows, embargo


def evaluate(catalog, expected_catalog, policy, expected_policy):
    rows, embargo = verify_catalog(catalog, expected_catalog)
    require(
        type(policy) is dict
        and set(policy) == POLICY_KEYS
        and policy["schema"] == "h4_prospective_scope_v1"
        and hex64(expected_policy)
        and pin(policy) == expected_policy
        and hex64(policy["strategy_protocol_sha256"])
        and millis(policy["prospective_freeze_ms"])
        and millis(policy["reviewed_history_through_ms"]),
        "POLICY",
    )
    seen = policy["inspected_source_manifest_shas"]
    require(
        type(seen) is list
        and 0 < len(seen) <= MAX_SEEN
        and all(hex64(s) for s in seen)
        and seen == sorted(set(seen)),
        "INSPECTED_INVENTORY",
    )
    seen = set(seen)
    boundary = (
        max(policy["prospective_freeze_ms"], policy["reviewed_history_through_ms"])
        + embargo
    )
    require(millis(boundary), "CLOCK_BOUND")
    statuses = Counter()
    for row in rows:
        if row["role"] != "DECLARED_HOLDOUT":
            continue
        if row["source_manifest_sha256"] in seen:
            statuses["REJECTED_PREVIOUSLY_INSPECTED_PIN"] += 1
        elif row["first_receiver_ms"] <= boundary:
            statuses["REJECTED_NOT_STRICTLY_AFTER_FREEZE_AND_EMBARGO"] += 1
        else:
            statuses["METADATA_ELIGIBLE_ONLY"] += 1
    count = statuses["METADATA_ELIGIBLE_ONLY"]
    total = sum(statuses.values())
    return {
        "schema": "h4_prospective_preflight_v1",
        "catalog_sha256": expected_catalog,
        "policy_sha256": expected_policy,
        "status": (
            "NO_DECLARED_HOLDOUT"
            if total == 0
            else "REJECTED_HOLDOUTS_PRESENT"
            if count != total
            else "METADATA_ELIGIBLE_ONLY"
        ),
        "holdout_counts": dict(statuses),
        "verified_feature_availability": False,
        "verified_plan_freeze_attestation": False,
        "verified_data_access_history": False,
        "verified_statistical_independence": False,
        "oos_approved": False,
        "execution_authorized": False,
    }


def load(path):
    with path.open("rb") as f:
        raw = f.read(MAX_JSON + 1)
    require(0 < len(raw) <= MAX_JSON, "INPUT_SIZE")
    return strict_json(raw)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("catalog", type=Path)
    p.add_argument("policy", type=Path)
    p.add_argument("--catalog-sha", required=True)
    p.add_argument("--policy-sha", required=True)
    a = p.parse_args()
    receipt = evaluate(load(a.catalog), a.catalog_sha, load(a.policy), a.policy_sha)
    print(json.dumps(receipt, sort_keys=True, allow_nan=False))
    return 0 if receipt["status"] == "METADATA_ELIGIBLE_ONLY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
