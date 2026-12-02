"""Opt-in U2 preview on existing bounded replay gateway, no production changes."""
from __future__ import annotations

import sqlite3
from urllib.parse import urlsplit

from u2_h5_registry_view import RegistryView
from v35_replay_service import ReplayDataset, StateRejected
from v35_unified_gateway import BoundedServer, UnifiedHandler

ROUTE = "/api/research/registry"
DENIED = {"research_admitted": False, "orders_enabled": False}


class ResearchViewHandler(UnifiedHandler):
    registry: RegistryView | None = None

    def do_GET(self):
        if len(self.path) > 512:
            return super().do_GET()
        parsed = urlsplit(self.path)
        if parsed.path != ROUTE:
            return super().do_GET()
        if parsed.query or parsed.fragment or parsed.netloc or parsed.scheme:
            self.send_obj(400, {"error": "U2_FIXED_ROUTE_ONLY", **DENIED})
            return
        if self.registry is None:
            self.send_obj(503, {"error": "U2_NO_PINNED_JOURNAL", **DENIED})
            return
        try:
            payload = self.registry.read()
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
            self.send_obj(503, {"error": "U2_JOURNAL_REJECTED", **DENIED})
            return
        self.send_obj(200, payload)


def server_for_registry_preview(
    dataset: ReplayDataset | None,
    registry: RegistryView | None,
    host: str = "127.0.0.1",
    port: int = 0,
) -> BoundedServer:
    if host != "127.0.0.1":
        raise StateRejected("LOOPBACK_ONLY")

    class Handler(ResearchViewHandler):
        pass

    Handler.dataset = dataset
    Handler.registry = registry
    return BoundedServer((host, port), Handler)
