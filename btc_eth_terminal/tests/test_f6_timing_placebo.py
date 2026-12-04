"""Pure synthetic clocks and calibration counts; does not invoke the F6 executor."""

import hashlib
import unittest
from fractions import Fraction

from f6_timing_placebo import HASH_SPACE, FrozenDensity, should_trigger


class PlaceboTests(unittest.TestCase):
    def test_independent_bytes_and_integer_cutoff(self):
        d = FrozenDensity(7, 19)
        self.assertEqual(d.threshold, int(Fraction(7, 19) * HASH_SPACE))
        for i in range(32):
            prefix = (
                '["f6_deterministic_timing_placebo_v1",20261204,'
                '"ETH-USD","2027-01-01",'
            )
            raw = f"{prefix}{i}]"
            tick = int.from_bytes(hashlib.sha256(raw.encode()).digest(), "big")
            self.assertEqual(
                should_trigger("ETH-USD", "2027-01-01", i, density=d, eligible=True),
                tick < d.threshold,
            )

    def test_repeated_schedule_and_product_separation(self):
        d = FrozenDensity(1, 2)

        def selection(product):
            return [
                should_trigger(product, "2027-01-01", n, density=d, eligible=True)
                for n in range(50)
            ]

        self.assertEqual(selection("BTC-USD"), selection("BTC-USD"))
        self.assertNotEqual(selection("ETH-USD"), selection("BTC-USD"))

    def test_boundary_retains_shared_no_entry_gate(self):
        def result(i, eligible):
            return should_trigger(
                "BTC-USD",
                "2027-01-01",
                i,
                density=FrozenDensity(1, 1),
                eligible=eligible,
            )

        self.assertTrue(result(1784, True))
        self.assertFalse(result(1785, True))
        self.assertFalse(result(1799, True))
        self.assertFalse(result(1784, False))
        with self.assertRaisesRegex(ValueError, "GRID"):
            result(1800, True)

    def test_rejects_undefined_rate_and_bad_coordinates(self):
        for n, total in ((0, 20), (1, 0), (2, 1), (1, 17851), (True, 1)):
            with (
                self.subTest(n=n, total=total),
                self.assertRaisesRegex(ValueError, "CALIBRATION"),
            ):
                FrozenDensity(n, total)
        for product, day, i, reason in (
            ("OTHER", "2027-01-01", 0, "IDENTITY"),
            ("ETH-USD", "20270101", 0, "UTC_DAY"),
            ("ETH-USD", "2027-02-29", 0, "UTC_DAY"),
            ("ETH-USD", "2027-01-01", True, "GRID"),
        ):
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(ValueError, reason),
            ):
                should_trigger(
                    product, day, i, density=FrozenDensity(1, 1), eligible=True
                )
