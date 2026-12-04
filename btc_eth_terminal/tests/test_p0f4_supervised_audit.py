"""Numerical 1800s scope fixtures, not wall-clock or market evidence."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from p0e4_quarantine_audit import verify, verify_supervised_metadata
from p0f4_offline_policy import NS, PolicyRejected
from p0f4_supervised_audit import reconcile_native_times, require_live_sample_span
from p0f_public_180s import PreflightRejected, coverage


def metadata():
    return {
        "source": "wss://advanced-trade-ws.coinbase.com",
        "products": ["BTC-USD", "ETH-USD"],
        "subscribed_channels": ["level2", "market_trades", "heartbeats"],
        "p0f4_supervised_duration": 1800,
        "required_duration_seconds": 1800,
        "finish_reason": "DURATION_REACHED",
        "complete_sequence_per_connection": True,
        "all_connections_have_snapshots": True,
        "connections": [{"id": 0, "integrity_fault": False}],
        "chunks": [{"file": "chunks/00000.jsonl", "archived_line_bytes": 9000}],
        "messages": 100,
        "bytes": 4000,
        "faults": [],
        "total_reconnects": 0,
        "rolling_policy": {
            "raw_budget_bytes": 500_000_000,
            "archived_jsonl_budget_bytes": 500_000_000,
        },
        "resource_telemetry": {
            "archive_budget_bytes": 500_000_000,
            "disk_reserve_bytes": 4 * 1024**3,
        },
    }


class SupervisedArchiveTests(unittest.TestCase):
    def test_source_and_resource_envelope_are_fixed(self):
        m = metadata()
        verify_supervised_metadata(m)
        for changes, err in (
            ({"p0f4_supervised_duration": True}, "SUPERVISED_SCOPE"),
            ({"required_duration_seconds": 1799}, "SUPERVISED_SCOPE"),
            ({"products": ["ETH-USD", "BTC-USD"]}, "SUPERVISED_SCOPE"),
            ({"source": "wrong"}, "SUPERVISED_SCOPE"),
            ({"faults": [{}]}, "SUPERVISED_SCOPE"),
            ({"bytes": 500_000_001}, "SUPERVISED_CAPS"),
            ({"chunks": [{"archived_line_bytes": 500_000_001}]}, "SUPERVISED_CAPS"),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, err):
                verify_supervised_metadata(m | changes)

    def test_legacy_audit_refuses_supervised_manifest_before_replay(self):
        m = metadata() | {
            "synthetic_fixture": False,
            "source_authentication": "PUBLIC_WEBSOCKET_NO_SIGNED_EXCHANGE_ATTESTATION",
            "adapter_variant": "P0E_QUARANTINE_EPOCH_WRITER",
            "production_candidate_never_admit": True,
            "finished": True,
            "status": "CAPTURE_INCOMPLETE_OR_INVALID",
            "ready_for_research": False,
            "orders_enabled": False,
            "strategy_execution_enabled": False,
            "executable_alpha_verified": False,
            "point_in_time_historical_availability_verified": False,
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            raw = json.dumps(m).encode()
            (root / "manifest.json").write_bytes(raw)
            with self.assertRaisesRegex(ValueError, "P0E4_SUPERVISED_SCOPE"):
                verify(root, hashlib.sha256(raw).hexdigest(), fixture=False)

    def test_receiver_time_bounds_and_trade_counts_from_numeric_archive(self):
        m = metadata()
        ready = 2 * NS
        receive = "2026-01-01T00:00:00.000Z"
        m["capture_window_start_ready_utc"] = receive
        products = m["products"]

        def row(mono, chan, events):
            wire = json.dumps(
                {"channel": chan, "events": events}, separators=(",", ":")
            )
            return (
                json.dumps(
                    {
                        "raw_text": wire,
                        "received_utc": receive,
                        "local_monotonic_ns": str(mono),
                    },
                    separators=(",", ":"),
                ).encode()
                + b"\n"
            )

        rows = [
            row(
                ready,
                "l2_data",
                [{"type": "snapshot", "product_id": p} for p in products],
            )
        ]
        rows.extend(
            row(ready + index * NS + 1, "heartbeats", [{"heartbeat_counter": index}])
            for index in range(1801)
        )
        last = ready + 1800 * NS
        rows.extend(
            (
                row(
                    last + 2,
                    "l2_data",
                    [{"type": "update", "product_id": p} for p in products],
                ),
                row(
                    last + 3,
                    "market_trades",
                    [
                        {
                            "type": "update",
                            "trades": [{"product_id": p} for p in products],
                        }
                    ],
                ),
            )
        )
        clock = {
            "node_start_ns": NS,
            "node_exit_ns": last + 10,
            "offset_lower_ns": 0,
            "offset_upper_ns": 0,
            "os_start_ns": NS,
            "os_exit_observed_ns": last + 10,
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "chunks").mkdir()
            raw = b"".join(rows)
            (root / m["chunks"][0]["file"]).write_bytes(raw)
            m["chunks"][0]["archived_line_bytes"] = len(raw)
            m["messages"] = len(rows)
            result = coverage(root, m, 1800, fixture_clock=clock)
            self.assertEqual(result["receiver_ready_span_ns"], 1800 * NS + 3)
            self.assertEqual(
                result["trade_records_after_ready"], dict.fromkeys(products, 1)
            )
            self.assertEqual(
                result["fixture_time_and_bytes"]["sealed_archive_line_bytes"], len(raw)
            )
            with self.assertRaisesRegex(PreflightRejected, "RECEIVER_SPAN"):
                coverage(root, m, 1801, fixture_clock=clock)

    def test_native_clocks_and_long_tap_cannot_be_substituted_by_180s(self):
        archive = {
            "offset_uncertainty_ns": 2,
            "ready_lower_ns": 100,
            "last_lower_ns": 1800 * NS,
        }
        reconcile_native_times(archive, archive)
        with self.assertRaisesRegex(PolicyRejected, "SUPERVISED_SEAL_CLOCK"):
            reconcile_native_times(archive, archive | {"ready_lower_ns": 99})
        with self.assertRaisesRegex(PolicyRejected, "SUPERVISED_TAP_SPAN"):
            require_live_sample_span(
                {"checked_state_span_ns": 185 * NS, "checked_state_samples": 350}
            )
        with self.assertRaisesRegex(PolicyRejected, "SUPERVISED_TAP_SAMPLES"):
            require_live_sample_span(
                {"checked_state_span_ns": 1775 * NS, "checked_state_samples": 1529}
            )
        require_live_sample_span(
            {"checked_state_span_ns": 1775 * NS, "checked_state_samples": 1530}
        )
