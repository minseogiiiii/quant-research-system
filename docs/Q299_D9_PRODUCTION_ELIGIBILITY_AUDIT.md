# D9 parallel production eligibility audit (2026-12-01)

This is a source audit, not a production change or approval. The D9 CI run 46744606060 tests commit 7216a5461110df0bd8a4838fb6d4cd196e6b6a86. No changes to its candidate or workload while running.

The exact primary admission validator btc_eth_terminal/backend/audit_soak.py (at 7216a546...) is stricter than the q293 forensic sealed-prefix scanner used in D8. D8B currently declares producer_release=q299d8_synthetic_collector, adapter_variant=D8B_EPOCH_BARRIER, synthetic_fixture=true, ready_for_research=false. The primary validator rejects the unsupported producer/rolling policy combination (lines 119-161), independently of q293 success. Further contract differences:
- missing full rolling_policy and max_capture_bytes; require exact bounded v20 caps and policy fields.
- missing sampled_from_utc and required_duration_seconds; actual timestamps/duration must be captured, not invented at finalization.
- incomplete resource_telemetry: only archived_jsonl_bytes. Require actual archive_budget_bytes, disk_reserve_bytes, disk_checks, peak_rss_bytes, write and fsync latency counters, min_available_disk_bytes; reconcile counts to archived files.
- final complete_sequence_per_connection intentionally false; all_connections_have_snapshots missing. These must derive from independently verified committed source state, and must never make synthetic or gapped captures eligible.
- worker failure may leave an unfinished manifest or unlisted tail. Do not fabricate a terminal successful manifest; preserve forensic-only sealed prefix and explicit failure record.
- retain synthetic restriction, do not simply rename producer_release or remove a provenance flag to pass. Design a complete v20-compatible synthetic qualification candidate with genuine measurements and existing safety flags. Validate primary audit_soak plus independent replay and q293 with negative controls. Preserve original production source until gates pass.
- Existing original Q299 36/36 gate only tests synthetic runtime; it does not certify live-source durability, arbitrary storage outages, or 24h capture. Real-market capture remains prohibited pending qualification.

Decision order: D9 B5 + all three original stress receipts; if failure, reproduce specific failure only. If pass, complete v20 contract and run both independent auditors before production eligibility review. Then U1 canonical reconciliation and exact unified regression; private token 401 and frozen v34.1 missing remain blockers. Restore Research Registry and existing research workspace thereafter. No new unrelated strategy features. No main merge, live 5h run, orders, or confirmed executable alpha.
