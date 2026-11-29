import unittest

from f5_predictive_diagnostics import corr


class AlignmentTests(unittest.TestCase):
    def test_correlations_reject_mismatched_lengths(self):
        for x, y in (([1], []), (list(range(30)), list(range(29)))):
            with (
                self.subTest(x=len(x), y=len(y)),
                self.assertRaisesRegex(ValueError, "CORRELATION_LENGTH_MISMATCH"),
            ):
                corr(x, y)

    def test_aligned_and_constant(self):
        values = list(range(30))
        self.assertAlmostEqual(corr(values, values), 1.0)
        self.assertIsNone(corr(values, [1] * 30))


if __name__ == "__main__":
    unittest.main()
