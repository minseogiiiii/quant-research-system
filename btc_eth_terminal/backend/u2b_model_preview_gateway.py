"""Opt-in model evidence route on the existing bounded U2 preview."""
from __future__ import annotations

import sqlite3
from urllib.parse import urlsplit

from u2_registry_preview_gateway import DENIED, ResearchViewHandler
from u2b_model_evidence import ModelEvidenceView
from v35_replay_service import ReplayDataset, StateRejected
from v35_unified_gateway import BoundedServer

MODEL_ROUTE = "/api/research/model"


class ModelEvidenceHandler(ResearchViewHandler):
    model: ModelEvidenceView | None = None

    def do_GET(self):
        if len(self.path) > 512:
            return super().do_GET()
        parsed = urlsplit(self.path)
        if parsed.path != MODEL_ROUTE:
            return super().do_GET()
        if parsed.query or parsed.fragment or parsed.netloc or parsed.scheme:
            self.send_obj(400, {"error": "U2B_FIXED_ROUTE_ONLY", **DENIED})
            return
        if self.model is None:
            self.send_obj(503, {"error": "U2B_NO_PINNED_MODEL", **DENIED})
            return
        try:
            payload = self.model.read()
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
            self.send_obj(503, {"error": "U2B_MODEL_REJECTED", **DENIED})
            return
        self.send_obj(200, payload)


def server_for_model_preview(
    dataset: ReplayDataset | None,
    model: ModelEvidenceView | None,
    host: str = "127.0.0.1",
    port: int = 0,
):
    if host != "127.0.0.1":
        raise StateRejected("LOOPBACK_ONLY")

    class Handler(ModelEvidenceHandler):
        pass

    Handler.dataset = dataset
    Handler.model = model
    Handler.registry = model.registry if model is not None else None
    return BoundedServer((host, port), Handler)
