"""Read-only result evidence on the existing opt-in U2 preview gateway."""
from __future__ import annotations

import sqlite3
from urllib.parse import urlsplit

from u2_registry_preview_gateway import DENIED
from u2b_model_preview_gateway import ModelEvidenceHandler
from u2c_result_evidence import ResultEvidenceView
from v35_replay_service import ReplayDataset, StateRejected
from v35_unified_gateway import BoundedServer

RESULT_ROUTE = "/api/research/result"


class ResultEvidenceHandler(ModelEvidenceHandler):
    result: ResultEvidenceView | None = None

    def do_GET(self):
        if len(self.path) > 512:
            return super().do_GET()
        parsed = urlsplit(self.path)
        if parsed.path != RESULT_ROUTE:
            return super().do_GET()
        if parsed.query or parsed.fragment or parsed.netloc or parsed.scheme:
            self.send_obj(400, {"error": "U2C_FIXED_ROUTE_ONLY", **DENIED})
            return
        if self.result is None:
            self.send_obj(503, {"error": "U2C_NO_PINNED_RESULT", **DENIED})
            return
        try:
            payload = self.result.read()
        except (OSError, ValueError, TypeError, KeyError, OverflowError, sqlite3.Error):
            self.send_obj(503, {"error": "U2C_RESULT_REJECTED", **DENIED})
            return
        self.send_obj(200, payload)


def server_for_result_preview(
    dataset: ReplayDataset | None,
    result: ResultEvidenceView | None,
    host: str = "127.0.0.1",
    port: int = 0,
):
    if host != "127.0.0.1":
        raise StateRejected("LOOPBACK_ONLY")

    class Handler(ResultEvidenceHandler):
        pass

    Handler.dataset = dataset
    Handler.result = result
    Handler.model = result.model if result is not None else None
    Handler.registry = result.model.registry if result is not None else None
    return BoundedServer((host, port), Handler)
