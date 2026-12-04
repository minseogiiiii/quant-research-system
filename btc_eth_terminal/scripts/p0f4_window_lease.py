"""Fixed 30-minute lease arithmetic; no gateway, listener, or collector launch."""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock

from p0f4_offline_policy import DURATION, NS, PRODUCTS, WINDOW_SLOTS, exact_int, need
from p0f4_segment_ledger import EDGE_SLOP_NS, SESSION

# Allow two seconds to open, two seconds to take the publisher's close anchor,
# then four seconds for the peers to receive it before native expiry.
EXPIRY_AFTER_NOMINAL_CLOSE = 8
DRAIN_AFTER_NOMINAL_CLOSE = 15


@dataclass(frozen=True)
class Lease:
    index: int
    opens_ns: int
    opens_until_ns: int
    duration_ns: int
    expiry_ns: int
    drain_until_ns: int


def leases(ready_ns):
    ready_ns = exact_int(ready_ns, 0, 2**63 - 1 - DURATION * NS, "LEASE_READY")
    result = []
    next_offsets = tuple(t for t, _ in WINDOW_SLOTS[1:]) + (DURATION,)
    for index, ((offset, duration), next_offset) in enumerate(
        zip(WINDOW_SLOTS, next_offsets, strict=True)
    ):
        open_at = ready_ns + offset * NS
        nominal_close = open_at + duration * NS
        expiry = nominal_close + EXPIRY_AFTER_NOMINAL_CLOSE * NS
        drain = nominal_close + DRAIN_AFTER_NOMINAL_CLOSE * NS
        need(
            nominal_close + 2 * EDGE_SLOP_NS
            < expiry
            < drain
            < ready_ns + next_offset * NS,
            "LEASE_COOLDOWN",
        )
        result.append(
            Lease(
                index,
                open_at,
                open_at + EDGE_SLOP_NS,
                duration * NS,
                expiry,
                drain,
            )
        )
    return tuple(result)


class LeaseLedger:
    """One-use peer reservations and monotonic closing proof for a single session."""

    def __init__(self, ready_ns, session):
        need(isinstance(session, str) and SESSION.fullmatch(session), "LEASE_SESSION")
        self._session = session
        self._leases = leases(ready_ns)
        self._index = 0
        self._peers = {}
        self._lock = Lock()

    def claim(self, *, index, product, session, now_ns):
        with self._lock:
            need(session == self._session, "LEASE_SESSION")
            need(
                self._index < len(self._leases)
                and type(index) is int
                and index == self._index
                and type(product) is str
                and product in PRODUCTS
                and product not in self._peers,
                "LEASE_UNAVAILABLE",
            )
            lease = self._leases[index]
            exact_int(now_ns, lease.opens_ns, lease.opens_until_ns, "LEASE_OPEN")
            self._peers[product] = now_ns
            return lease.expiry_ns

    def finish_slot(
        self,
        *,
        index,
        session,
        opened_ns,
        closed_ns,
        rotated_by_product,
        drained_ns,
        active_streams,
    ):
        with self._lock:
            need(session == self._session, "LEASE_SESSION")
            need(
                self._index < len(self._leases)
                and type(index) is int
                and index == self._index
                and set(self._peers) == PRODUCTS
                and isinstance(rotated_by_product, dict)
                and set(rotated_by_product) == PRODUCTS,
                "LEASE_DUAL_PRODUCT",
            )
            lease = self._leases[index]
            exact_int(
                opened_ns, max(self._peers.values()), lease.opens_until_ns, "LEASE_OPEN"
            )
            exact_int(
                closed_ns,
                opened_ns + lease.duration_ns,
                opened_ns + lease.duration_ns + EDGE_SLOP_NS,
                "LEASE_CLOSE",
            )
            for now_ns in rotated_by_product.values():
                exact_int(
                    now_ns, lease.expiry_ns, lease.drain_until_ns, "LEASE_ROTATION"
                )
            exact_int(
                drained_ns,
                max(rotated_by_product.values()),
                lease.drain_until_ns,
                "LEASE_DRAIN",
            )
            exact_int(active_streams, 0, 0, "LEASE_SLOTS")
            self._index += 1
            self._peers.clear()

    def seal(self):
        with self._lock:
            need(self._index == len(self._leases), "LEASE_INCOMPLETE")
            return {
                "windows": self._index,
                "peers": self._index * len(PRODUCTS),
                "capture_authorized": False,
                "orders_enabled": False,
            }
