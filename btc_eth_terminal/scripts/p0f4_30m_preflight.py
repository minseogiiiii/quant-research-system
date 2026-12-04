"""Produce a non-authorizing 30-minute candidate plan. Never launch a process."""

from __future__ import annotations

from p0f4_capacity import capacity, f3_projection
from p0f4_fixture_receipt import verify_fixture_zip
from p0f4_offline_policy import (
    DURATION,
    F3_COMMIT,
    F3_RUN,
    F3_ZIP,
    f3_archive,
    make_plan,
    need,
)

F3_ARTIFACT = 15822375061
F4_ARTIFACT = 15851715077
F4_RUN = 47352842364
F4_ATTEMPT = 1
F4_COMMIT = "79196e8aa7bedfe3fc5d59301520e9f35469f632"
F4_ZIP = "254f7009f581fbae2f2fd5454d39531e88512a1303722eaa9d7eeb18ce2e0993"


def contract(disk_free_bytes):
    """Internal candidate limits; call check_preflight for evidence validation."""
    plan = make_plan(disk_free_bytes)
    cap = capacity(DURATION)
    return plan | {
        "scope": "PUBLIC_READ_ONLY_CANDIDATE",
        "endpoint": "wss://advanced-trade-ws.coinbase.com",
        "products": ["BTC-USD", "ETH-USD"],
        "raw_capture_limit_bytes": min(
            plan["raw_budget_bytes"], cap["total_raw_frame_bytes"]
        ),
        "encoded_jsonl_limit_bytes": cap["total_encoded_line_bytes"],
        "message_limit": cap["messages"],
        "max_encoded_line_bytes": cap["encoded_line_bytes"],
        "max_sse_burst": cap["sse_burst_rows"],
        "max_sse_recent_states_per_product": cap["sse_recent_states_per_product"],
        "max_reconnects": 0,
        "max_attempts_per_authorization": 1,
        "gateway_bind": "127.0.0.1",
        "actual_target_host_admission_required": True,
        "separate_entry_contract_required": True,
        "execution_scope_verification_required": True,
        "market_data_collected": False,
        "research_admitted": False,
    }


def check_preflight(f3_zip, f4_zip, *, disk_free_bytes):
    plan = contract(disk_free_bytes)
    f3_archive(f3_zip)
    fixture = verify_fixture_zip(
        f4_zip,
        zip_sha=F4_ZIP,
        source_sha=F4_COMMIT,
        run_id=F4_RUN,
        run_attempt=F4_ATTEMPT,
    )
    need(
        fixture["windows"] == len(plan["sse_windows_start_duration_seconds"]),
        "PRECHECK_WINDOWS",
    )
    return {
        "schema": "p0f4_30m_preflight_v1",
        "status": "PREREQUISITE_EVIDENCE_VERIFIED_NO_LAUNCH",
        "f3": {
            "artifact_id": F3_ARTIFACT,
            "run_id": F3_RUN,
            "source_sha": F3_COMMIT,
            "zip_sha": F3_ZIP,
        },
        "f4": {
            "artifact_id": F4_ARTIFACT,
            "run_id": F4_RUN,
            "source_sha": F4_COMMIT,
            "zip_sha": F4_ZIP,
        },
        "candidate": plan,
        "f3_capacity_reference": f3_projection(),
    }
