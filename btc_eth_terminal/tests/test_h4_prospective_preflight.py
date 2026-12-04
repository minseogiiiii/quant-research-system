"""Construct synthetic metadata; no historical or live prices used."""

import unittest

from h4_prospective_preflight import CATALOG_FALSE, evaluate, pin


def epoch(letter, start, role="DECLARED_HOLDOUT"):
    source = letter * 64
    return {
        "role": role,
        "source_kind": "ARCHIVE_REPLAY",
        "source_manifest_sha256": source,
        "epoch": source + ":0",
        "first_receiver_ms": start,
        "last_receiver_ms": start + 100,
        "dataset_receipt_sha256": "0" * 64,
        "source_messages": 2,
        "table_sha256": {k: "d" * 64 for k in ("packets", "trades", "l2")},
    }


def make_catalog(*rows, kind="ARCHIVE_REPLAY"):
    result = {
        "schema": "h4_native_cross_session_catalog_v1",
        "source_kind": kind,
        "nonoverlapping_source_intervals": True,
        "embargo_ms": 500,
        "session_count": len(rows),
        "source_messages": sum(r["source_messages"] for r in rows),
        "sessions": list(rows),
        "role_counts": {
            role: sum(r["role"] == role for r in rows)
            for role in ("DEVELOPMENT", "VALIDATION", "DECLARED_HOLDOUT")
        },
    } | dict.fromkeys(CATALOG_FALSE, False)
    return result | {"catalog_sha256": pin(result)}


def policy():
    return {
        "schema": "h4_prospective_scope_v1",
        "strategy_protocol_sha256": "f" * 64,
        "prospective_freeze_ms": 10000,
        "reviewed_history_through_ms": 12000,
        "inspected_source_manifest_shas": ["a" * 64],
    }


def review(cat, p=None):
    p = policy() if p is None else p
    return evaluate(cat, cat["catalog_sha256"], p, pin(p))


class PreflightTests(unittest.TestCase):
    def test_clears_only_metadata_after_frozen_boundary(self):
        result = review(make_catalog(epoch("b", 12501)))
        self.assertEqual(result["status"], "METADATA_ELIGIBLE_ONLY")
        self.assertEqual(result["holdout_counts"], {"METADATA_ELIGIBLE_ONLY": 1})
        self.assertFalse(result["verified_feature_availability"])
        self.assertFalse(result["verified_plan_freeze_attestation"])
        self.assertFalse(result["verified_data_access_history"])
        self.assertFalse(result["oos_approved"])
        self.assertFalse(result["execution_authorized"])

    def test_mixed_catalog_keeps_all_refusals_visible(self):
        receipt = review(
            make_catalog(epoch("b", 12500), epoch("a", 13000), epoch("c", 14000))
        )
        self.assertEqual(receipt["status"], "REJECTED_HOLDOUTS_PRESENT")
        self.assertEqual(
            receipt["holdout_counts"],
            {
                "REJECTED_NOT_STRICTLY_AFTER_FREEZE_AND_EMBARGO": 1,
                "REJECTED_PREVIOUSLY_INSPECTED_PIN": 1,
                "METADATA_ELIGIBLE_ONLY": 1,
            },
        )

    def test_no_holdout_and_synthetic_source_are_distinct(self):
        dev = make_catalog(epoch("a", 7000, "DEVELOPMENT"))
        self.assertEqual(review(dev)["status"], "NO_DECLARED_HOLDOUT")
        fixture = make_catalog(epoch("b", 15000), kind="SYNTHETIC_TEST_ONLY")
        with self.assertRaisesRegex(ValueError, "CATALOG_CONTRACT"):
            review(fixture)

    def test_duplicate_overlap_role_drift_and_interrole_embargo(self):
        for rows, reason in (
            ((epoch("b", 15000), epoch("b", 15001)), "ROW"),
            ((epoch("b", 15000), epoch("c", 15001)), "BOUNDARY"),
            ((epoch("b", 15000), epoch("c", 16000, "DEVELOPMENT")), "BOUNDARY"),
            ((epoch("b", 15000, "DEVELOPMENT"), epoch("c", 15600)), "BOUNDARY"),
        ):
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(ValueError, reason),
            ):
                review(make_catalog(*rows))

    def test_policy_and_catalog_are_bound_to_external_pins(self):
        cat = make_catalog(epoch("b", 15000))
        p = policy()
        with self.assertRaisesRegex(ValueError, "CATALOG_PIN"):
            evaluate(cat, "1" * 64, p, pin(p))
        with self.assertRaisesRegex(ValueError, "POLICY"):
            evaluate(cat, cat["catalog_sha256"], p, "1" * 64)
        p["inspected_source_manifest_shas"].append("a" * 64)
        with self.assertRaisesRegex(ValueError, "INSPECTED_INVENTORY"):
            review(cat, p)
