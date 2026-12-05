"""Seven bounded real socket windows over one guarded synthetic collector."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from p0f2_live_observer import compare
from p0f3_http_sse import (
    MAX_ROWS,
    MAX_STREAM_BYTES,
    GatewayRejected,
    GatewayWitness,
    digest,
    frame,
    verify_http_version,
)
from p0f4_failure_diagnostics import SAFE_CODES
from p0f4_fixture_schedule import OFFSETS, OPEN_SLOP_NS, WINDOW_SECONDS, FixtureSchedule
from p0f4_guarded_fixture import GuardedTap
from p0f4_offline_policy import NS, PRODUCTS, PolicyRejected, need
from p0f4_segment_ledger import verify_segment_prefix, verify_segments
from p0f4_window_lease import LeaseLedger
from p0f_public_180s import F4_SEGMENTED_FIXTURE_DURATION, assess, capture
from v36_live_gateway import server_for_live


class SegmentedGateway(GatewayWitness):
    def __init__(self, *, fixture=True):
        super().__init__(fixture=fixture)
        self.ready = threading.Event()
        self.complete = threading.Event()
        self.schedule = self.lease_ledger = None
        self.windows = []
        self.anchor = {}

    @property
    def open_slop_ns(self):
        return OPEN_SLOP_NS

    def duration_ns(self, index):
        return WINDOW_SECONDS * NS

    def make_schedule(self, health, now_ns):
        schedule = FixtureSchedule.from_health(health, now_ns)
        return schedule, LeaseLedger.for_fixture(schedule)

    def verify_windows(self):
        return verify_segments(self.windows, fixture_schedule=self.schedule)

    def verify_progress(self, window):
        return verify_segment_prefix(
            [*self.windows, window], fixture_schedule=self.schedule
        )

    def timing_receipt(self):
        return {
            "fixture_native_rotation_verified": True,
            "fixture_lease_gate": self.lease_ledger.seal(),
        }

    def start(self, engine):
        need(engine.mode == self.mode, "SEGMENT_FIXTURE_MODE")
        self.engine = engine
        key = "fixture_lease_claim" if self.fixture else "supervised_lease_claim"
        self.server = server_for_live(
            engine, host="127.0.0.1", port=0, **{key: self.claim_lease}
        )
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.runner = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.runner.start()
        client = threading.Thread(target=self.coordinate, daemon=True)
        self.clients.append(client)
        client.start()

    def observe(self, engine):
        with engine._cv:
            super().observe(engine)
            if not self.ready.is_set() and (
                engine.status == "HEALTHY" and all(self.published[p] for p in PRODUCTS)
            ):
                self.schedule, self.lease_ledger = self.make_schedule(
                    engine.health(),
                    time.monotonic_ns(),
                )
                self.ready.set()

    def claim_lease(self, product, session, now_ns, open_version):
        need(self.lease_ledger is not None, "SEGMENT_LEASE_NOT_READY")
        expiry = self.lease_ledger.claim_current(
            product=product,
            session=session,
            now_ns=now_ns,
        )
        with self.engine._cv:
            need(product not in self.anchor, "SEGMENT_SECOND_HANDSHAKE")
            self.anchor[product] = open_version
        return expiry

    def checkpoint(self):
        failure = self.failure.get("segments")
        if failure is not None:
            # Coordinator stored a final, allowlisted code, not a need() suffix.
            raise PolicyRejected(failure)

    def wait_until(self, goal):
        while time.monotonic_ns() < goal:
            self.checkpoint()
            need(not self.stop.is_set(), "SEGMENT_STOPPED")
            self.stop.wait(min(0.015, max(0, (goal - time.monotonic_ns()) / NS)))

    def peer(self, product, session, opened, seen):
        try:
            return self.read_peer(product, session, opened, seen)
        except TimeoutError:
            raise PolicyRejected("P0F4_SEGMENT_PEER_SOCKET_TIMEOUT") from None
        except URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise PolicyRejected("P0F4_SEGMENT_PEER_SOCKET_TIMEOUT") from None
            raise

    def read_peer(self, product, session, opened, seen):
        opener = build_opener(ProxyHandler({}))
        query = urlencode({"product": product})
        sse, http = [], []
        with opener.open(self.base + "/api/v36/stream?" + query, timeout=4) as resp:
            need(
                resp.status == 200
                and resp.headers.get_content_type() == "text/event-stream",
                "SEGMENT_STREAM_HTTP",
            )
            kind, cursor, hello, total = frame(resp)
            need(
                kind == "source"
                and cursor is None
                and hello["session_id"] == session
                and hello["product"] == product
                and hello["mode"] == self.mode
                and hello["trading_enabled"] is False
                and hello["execution_authorized"] is False,
                "SEGMENT_HANDSHAKE",
            )
            with self.lock:
                opened[product] = time.monotonic_ns()
            for _ in range(MAX_ROWS + 4):
                kind, cursor, row, size = frame(resp)
                total += size
                need(total <= MAX_STREAM_BYTES, "SEGMENT_WIRE_BYTES")
                if kind == "stream_rotation":
                    rotated = time.monotonic_ns()
                    need(
                        cursor is None
                        and row["session_id"] == session
                        and sse
                        and row["after"] == sse[-1][0]
                        and row["reason"] == "BOUNDED_CONNECTION_LIFETIME"
                        and resp.read(1) == b"",
                        "SEGMENT_ROTATION",
                    )
                    return {
                        "sse": sse,
                        "http": http,
                        "sse_bytes": total,
                        "rotated_ns": rotated,
                    }
                if kind == "heartbeat":
                    need(
                        cursor is None
                        and row["session_id"] == session
                        and sse
                        and row["last_state_version"] == sse[-1][0]
                        and row["trading_enabled"] is False,
                        "SEGMENT_HEARTBEAT",
                    )
                    continue
                need(
                    kind == ("snapshot" if not sse else "state")
                    and len(sse) < MAX_ROWS,
                    "SEGMENT_FRAME_ORDER",
                )
                v = self.validate_row(product, session, row, cursor)
                need(not sse or v > sse[-1][0], "SEGMENT_PEER_ORDER")
                route = "/api/v36/state?" + urlencode(
                    {
                        "product": product,
                        "session": session,
                        "version": v,
                    }
                )
                code, body = self.get(opener, route)
                verify_http_version(code, body, row, product, session)
                sse.append((v, digest(row)))
                http.append((v, digest(body["state"])))
                with self.lock:
                    seen[product] = v
        need(False, "SEGMENT_FRAME_COUNT")

    def take_window(self, pool, index):
        schedule = self.schedule
        nominal, _, limit = schedule.slot(index)
        self.wait_until(nominal)
        schedule.check_health(self.engine.health())
        with self.engine._cv:
            self.anchor.clear()
        opened, seen = {}, {}
        peers = {
            p: pool.submit(self.peer, p, schedule.session, opened, seen)
            for p in PRODUCTS
        }
        while True:
            with self.lock:
                if len(opened) == len(PRODUCTS):
                    start = max(opened.values())
                    break
            for item in peers.values():
                if item.done():
                    item.result()
                    need(False, "SEGMENT_PREMATURE_EOF")
            need(
                time.monotonic_ns() <= nominal + self.open_slop_ns, "SEGMENT_OPEN_LATE"
            )
            time.sleep(0.005)
        self.wait_until(start + self.duration_ns(index))
        with self.engine._cv:
            closed = time.monotonic_ns()
            first = dict(self.anchor)
            last = {p: self.engine.rows[p][-1]["state_version"] for p in PRODUCTS}
        while True:
            with self.lock:
                if all(seen.get(p, -1) >= last[p] for p in PRODUCTS):
                    break
            for task in peers.values():
                if task.done():
                    task.result()
                    need(False, "SEGMENT_EOF_BEFORE_CLOSE_ANCHOR")
            need(time.monotonic_ns() <= limit - NS // 4, "SEGMENT_CLOSE_ANCHOR_LATE")
            time.sleep(0.005)
        results = {
            p: f.result(timeout=max(0.001, (limit - time.monotonic_ns()) / NS))
            for p, f in peers.items()
        }
        while self.server.metrics()["active_sse_connections"]:
            need(time.monotonic_ns() <= limit, "SEGMENT_SOCKET_DRAIN")
            time.sleep(0.005)
        drained = time.monotonic_ns()
        schedule.check_health(self.engine.health())
        self.lease_ledger.finish_slot(
            index=index,
            session=schedule.session,
            opened_ns=start,
            closed_ns=closed,
            rotated_by_product={p: row["rotated_ns"] for p, row in results.items()},
            drained_ns=drained,
            active_streams=self.server.metrics()["active_sse_connections"],
        )
        for p, result in results.items():
            need(
                closed < result["rotated_ns"] <= drained <= limit,
                "SEGMENT_NATIVE_ROTATION",
            )
            a, b = first[p], last[p]
            with self.engine._cv:
                published = [(v, h) for v, h in self.published[p] if a <= v <= b]
            # A publication may have been consumed before the terminal snapshot
            # but observed by the independent F3 tap callback after the cutoff.
            # The version boundary is frozen under the publisher lock above.
            for wire in ("http", "sse"):
                result[wire] = [(v, h) for v, h in result[wire] if v <= b]
            result.update(open_version=a, close_version=b, published=published)
        return {
            "index": index,
            "session_before": schedule.session,
            "session_after": schedule.session,
            "source_healthy_before": True,
            "source_healthy_after": True,
            "orders_enabled": False,
            "opened_ns": start,
            "closed_ns": closed,
            "drained_ns": drained,
            "active_streams_after": 0,
            "products": results,
        }

    def coordinate(self):
        try:
            deadline = time.monotonic() + 8
            while not self.ready.wait(0.025):
                if self.stop.is_set():
                    return
                need(time.monotonic() <= deadline, "SEGMENT_READY_TIMEOUT")
            if self.stop.is_set():
                return
            with ThreadPoolExecutor(max_workers=len(PRODUCTS)) as pool:
                for i in range(len(OFFSETS)):
                    window = self.take_window(pool, i)
                    self.verify_progress(window)
                    self.windows.append(window)
            self.verify_windows()
            self.complete.set()
        except Exception as exc:
            if isinstance(exc, TimeoutError):
                reason = "P0F4_SEGMENT_PEER_DEADLINE"
            elif isinstance(exc, (PolicyRejected, GatewayRejected)):
                reason = str(exc)
            else:
                reason = ""
            self.failure["segments"] = (
                reason if reason in SAFE_CODES else "P0F4_SEGMENT_CLIENT"
            )

    def drain(self, engine):
        self.checkpoint()
        need(
            self.complete.is_set()
            and self.server.metrics()["active_sse_connections"] == 0,
            "SEGMENT_INCOMPLETE_BEFORE_EOF",
        )

    def finish(self):
        self.checkpoint()
        need(self.complete.is_set(), "SEGMENT_RUN_INCOMPLETE")
        metrics = self.server.metrics()
        need(
            metrics["sse_completed"] == len(OFFSETS) * len(PRODUCTS)
            and metrics["sse_aborted"] == 0
            and metrics["active_sse_connections"] == 0,
            "SEGMENT_NATIVE_DRAIN",
        )
        opener = build_opener(ProxyHandler({}))
        session = self.schedule.session
        for product in PRODUCTS:
            query = urlencode({"product": product})
            v = self.windows[-1]["products"][product]["close_version"]
            need(
                self.get(opener, "/api/v36/snapshot?" + query)[0] == 503,
                "SEGMENT_REVOKE_SNAPSHOT",
            )
            route = "/api/v36/state?" + query + f"&session={session}&version={v}"
            need(self.get(opener, route)[0] == 409, "SEGMENT_REVOKE_VERSION")
            cursor = {"Last-Event-ID": f"v36:{session}:{product}:{v}"}
            need(
                self.get(opener, "/api/v36/stream?" + query, cursor)[0] == 409,
                "SEGMENT_REVOKE_CURSOR",
            )
        return {
            **self.verify_windows(),
            **self.timing_receipt(),
            "eof_revocation_verified": True,
        }


class SegmentedTap(GuardedTap):
    def checkpoint(self):
        super().checkpoint()
        self.transport.checkpoint()


def run_segmented_fixture(work):
    with SegmentedGateway() as gateway, SegmentedTap(transport=gateway) as tap:
        root, pin, process = capture(
            work,
            fixture=True,
            observer=tap,
            f4_fixture_guard=True,
            f4_segmented_fixture=True,
        )
        segments = gateway.finish()
        source = assess(
            root,
            pin,
            fixture=True,
            duration=F4_SEGMENTED_FIXTURE_DURATION,
            fixture_clock=process["fixture_clock"],
        )
        archive = compare(root, pin, source, tap.result, fixture=True)
        evidence = source["coverage"]["fixture_time_and_bytes"]
        gateway.schedule.reconcile_archive_ready(evidence)
        need(
            evidence["sealed_archive_line_bytes"] == archive["tap"]["bytes"]
            and evidence["sealed_messages"] == archive["tap"]["messages"]
            and process["fixture_process_witness"]["session_empty_after_wait"],
            "SEGMENTED_SEAL_PARITY",
        )
    return {
        "segments": segments,
        "source": source,
        "archive": archive,
        "process": process,
    }
