import unittest
from concurrent.futures import ThreadPoolExecutor

from p0f4_offline_policy import NS, PRODUCTS, PolicyRejected
from p0f4_window_lease import LeaseLedger, leases

READY = 42 * NS
SESSION = "b" * 32


def open_pair(gate, lease):
    for product in PRODUCTS:
        gate.claim(
            index=lease.index,
            product=product,
            session=SESSION,
            now_ns=lease.opens_until_ns,
        )


def completion(lease):
    return {
        "index": lease.index,
        "session": SESSION,
        "opened_ns": lease.opens_until_ns,
        "closed_ns": lease.opens_until_ns + lease.duration_ns + 2 * NS,
        "rotated_by_product": dict.fromkeys(PRODUCTS, lease.expiry_ns),
        "drained_ns": lease.drain_until_ns,
        "active_streams": 0,
    }


class WindowLeaseTests(unittest.TestCase):
    def test_all_seven_windows_close_and_drain_before_next_slot(self):
        plan = leases(READY)
        gate = LeaseLedger(READY, SESSION)
        self.assertEqual([x.duration_ns // NS for x in plan], [240] * 6 + [120])
        self.assertEqual(sum(x.duration_ns for x in plan), 1560 * NS)
        self.assertEqual(
            [
                b.opens_ns - a.drain_until_ns
                for a, b in zip(plan[:-1], plan[1:], strict=True)
            ],
            [5 * NS] * 6,
        )
        self.assertEqual(READY + 1800 * NS - plan[-1].drain_until_ns, 75 * NS)
        for lease in plan:
            open_pair(gate, lease)
            gate.finish_slot(**completion(lease))
        self.assertEqual(
            gate.seal(),
            {
                "windows": 7,
                "peers": 14,
                "capture_authorized": False,
                "orders_enabled": False,
            },
        )

    def test_reject_time_boundary_session_drift_and_skipping(self):
        first, second, *_ = leases(READY)
        g = LeaseLedger(READY, SESSION)
        good = {
            "index": 0,
            "product": "BTC-USD",
            "session": SESSION,
            "now_ns": first.opens_ns,
        }
        for delta, error in (
            ({"now_ns": first.opens_ns - 1}, "LEASE_OPEN"),
            ({"now_ns": first.opens_until_ns + 1}, "LEASE_OPEN"),
            ({"session": "a" * 32}, "LEASE_SESSION"),
            ({"index": 1, "now_ns": second.opens_ns}, "LEASE_UNAVAILABLE"),
            ({"product": "ANY"}, "LEASE_UNAVAILABLE"),
        ):
            with (
                self.subTest(delta=delta),
                self.assertRaisesRegex(PolicyRejected, error),
            ):
                g.claim(**(good | delta))
        self.assertEqual(g.claim(**good), first.expiry_ns)
        with self.assertRaisesRegex(PolicyRejected, "LEASE_DUAL_PRODUCT"):
            g.finish_slot(**completion(first))
        with self.assertRaisesRegex(PolicyRejected, "LEASE_INCOMPLETE"):
            g.seal()

    def test_reject_before_expiry_or_late_drain_and_unreleased_slot(self):
        first = leases(READY)[0]
        g = LeaseLedger(READY, SESSION)
        open_pair(g, first)
        base = completion(first)
        for delta, error in (
            (
                {"rotated_by_product": dict.fromkeys(PRODUCTS, first.expiry_ns - 1)},
                "LEASE_ROTATION",
            ),
            ({"drained_ns": first.drain_until_ns + 1}, "LEASE_DRAIN"),
            ({"closed_ns": base["opened_ns"] + first.duration_ns - 1}, "LEASE_CLOSE"),
            ({"active_streams": 1}, "LEASE_SLOTS"),
        ):
            with (
                self.subTest(delta=delta),
                self.assertRaisesRegex(PolicyRejected, error),
            ):
                g.finish_slot(**(base | delta))
        g.finish_slot(**base)

    def test_simultaneous_duplicate_peer_cannot_get_two_leases(self):
        first = leases(READY)[0]
        g = LeaseLedger(READY, SESSION)

        def try_claim(_):
            try:
                return g.claim(
                    index=0, product="ETH-USD", session=SESSION, now_ns=first.opens_ns
                )
            except PolicyRejected:
                return None

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(try_claim, range(16)))
        self.assertEqual(results.count(first.expiry_ns), 1)
        self.assertEqual(results.count(None), 15)
