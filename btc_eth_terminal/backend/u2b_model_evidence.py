"""Immutable model evidence links to the pre-registered H5 trial.

Verify bytes and declared temporal boundaries, never deserialize model code.
This is not a training audit, holdout audit, or return-series validation.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from h5_experiment_registry import hex64, sha
from independent_soak_replay import strict_json
from u2_h5_registry_view import RegistryView

MANIFEST_LIMIT = 65536
ARTIFACTS = {
    "dataset_catalog_sha256": ("dataset.json", 2_000_000),
    "strategy_code_sha256": ("strategy.source", 2_000_000),
    "cost_policy_sha256": ("cost.json", 65536),
    "split_policy_sha256": ("split.json", 65536),
    "feature_policy_sha256": ("features.json", 65536),
    "model_sha256": ("model.bin", 32 * 1024 * 1024),
}
MANIFEST_KEYS = {
    "schema", "source_kind", "artifacts", "training_start_ms",
    "training_end_ms", "last_training_label_available_ms",
    "model_available_ms", "oos_start_ms", "oos_end_ms", "embargo_ms",
}
SPLIT_KEYS = {"schema", "oos_start_ms", "oos_end_ms", "embargo_ms"}
RIGHT_CLOSED = "BAR_END_RIGHT_CLOSED"
PRE_PACKET_LEFT_CLOSED = "BAR_END_LEFT_CLOSED_PRE_PACKET"


def require(ok, reason):
    if not ok:
        raise ValueError("U2B_" + reason)


def read_bytes(path, limit):
    require(
        path.is_absolute()
        and path.is_file()
        and not any(p.is_symlink() for p in (path, *path.parents)),
        "UNSAFE_PATH",
    )
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    require(0 < len(raw) <= limit, "FILE_BOUND")
    return raw


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class ModelEvidenceView:
    registry: RegistryView
    root: Path
    manifest_sha256: str

    def read(self):
        require(hex64(self.manifest_sha256), "MANIFEST_PIN")
        require(
            self.root.is_absolute()
            and self.root.is_dir()
            and not any(p.is_symlink() for p in (self.root, *self.root.parents)),
            "ROOT",
        )
        expected = {"manifest.json"} | {name for name, _ in ARTIFACTS.values()}
        require({p.name for p in self.root.iterdir()} == expected, "INVENTORY")
        raw = read_bytes(self.root / "manifest.json", MANIFEST_LIMIT)
        require(digest(raw) == self.manifest_sha256, "MANIFEST_MISMATCH")
        model = strict_json(raw)
        require(
            type(model) is dict
            and set(model) == MANIFEST_KEYS
            and model["schema"] == "u2b_model_evidence_v1"
            and model["source_kind"] in ("SYNTHETIC_TEST_ONLY", "DEVELOPMENT")
            and type(model["artifacts"]) is dict
            and set(model["artifacts"]) == set(ARTIFACTS)
            and all(hex64(x) for x in model["artifacts"].values()),
            "MANIFEST_SCHEMA",
        )
        clock = (
            "training_start_ms", "training_end_ms",
            "last_training_label_available_ms", "model_available_ms",
            "oos_start_ms", "oos_end_ms", "embargo_ms",
        )
        require(
            all(type(model[key]) is int and 0 <= model[key] < 2**53 for key in clock),
            "CLOCK_TYPE",
        )
        start, end, label, available, oos, stop, embargo = (
            model[key] for key in clock
        )
        require(
            0 < start < end <= label <= available <= oos < stop
            and label < oos - embargo,
            "CAUSAL_DECLARATION",
        )
        journal = self.registry.read()
        require(journal["source_kind"] == model["source_kind"], "SOURCE_KIND")
        pins = model["artifacts"]
        require(
            all(pins[key] == value for key, value in journal["lineage"].items()),
            "PLAN_LINEAGE",
        )
        # The model manifest must already be committed inside the H5 PLAN via
        # the canonical trial parameter hash, not linked after seeing outcomes.
        trial_id = sha({"model_manifest_sha256": self.manifest_sha256})
        matches = [t for t in journal["trials"] if t["trial_id"] == trial_id]
        require(len(matches) == 1, "MODEL_NOT_PREREGISTERED")
        split = None
        for key, (name, limit) in ARTIFACTS.items():
            content = read_bytes(self.root / name, limit)
            require(digest(content) == pins[key], "ARTIFACT_MISMATCH")
            if name == "split.json":
                split = strict_json(content)
        require(
            type(split) is dict
            and (
                (
                    set(split) == SPLIT_KEYS
                    and split["schema"] == "u2b_split_policy_v1"
                )
                or (
                    set(split) == SPLIT_KEYS | {"return_clock"}
                    and split["schema"] == "u2b_split_policy_v2"
                    and split["return_clock"] == PRE_PACKET_LEFT_CLOSED
                )
            )
            and all(
                type(split[k]) is int and split[k] == model[k]
                for k in ("oos_start_ms", "oos_end_ms", "embargo_ms")
            ),
            "SPLIT_DECLARATION_MISMATCH",
        )
        return {
            "schema": "u2b_model_evidence_view_v1",
            "model_manifest_sha256": self.manifest_sha256,
            "source_kind": model["source_kind"],
            "plan_sha256": journal["plan_sha256"],
            "head_sha256": journal["head_sha256"],
            "trial": matches[0],
            "artifacts": pins,
            "declared_clock": {key: model[key] for key in clock},
            "return_clock": split.get("return_clock", RIGHT_CLOSED),
            "artifact_bytes_verified": True,
            "preregistered_trial_binding_verified": True,
            "declared_temporal_order_verified": True,
            "actual_training_provenance_verified": False,
            "point_in_time_features_verified": False,
            "holdout_independence_verified": False,
            "result_payloads_verified": False,
            "cost_realism_verified": False,
            "historical_r14_imported": False,
            "research_admitted": False,
            "executable_alpha_verified": False,
            "orders_enabled": False,
        }
