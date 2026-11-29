"""Regression tests for replay composition and historical address stability."""
import copy
import unittest
from combine_kuiper_replays import PIN_FIELDS, validate_intervals, verify_baseline
from replay_kuiper import GROUPS


class CombinationTests(unittest.TestCase):
    def setUp(self):
        self.baseline = dict.fromkeys(PIN_FIELDS, "pin")
        self.baseline.update(schema="vedic.kuiper.coverage.v1",
                             verified_commands=1, intervals={"a": [10, 12]})
        self.current = copy.deepcopy(self.baseline)
        self.current["intervals"]["b"] = [15, 18]

    def test_preserve(self):
        verify_baseline(self.current, self.baseline)

    def test_shift(self):
        self.current["intervals"]["a"] = [11, 13]
        with self.assertRaisesRegex(ValueError, "previous interval"):
            verify_baseline(self.current, self.baseline)

    def test_missing(self):
        del self.current["intervals"]["a"]
        with self.assertRaisesRegex(ValueError, "previous interval"):
            verify_baseline(self.current, self.baseline)

    def test_pin(self):
        self.current["producer_commit"] = "other"
        with self.assertRaisesRegex(ValueError, "baseline pins"):
            verify_baseline(self.current, self.baseline)

    def test_same_commit_overlap(self):
        validate_intervals({"a": [1, 5], "b": [4, 8]},
                           {"a": ("repo", "one"), "b": ("repo", "one")})

    def test_different_commit_overlap(self):
        with self.assertRaisesRegex(ValueError, "cross-group"):
            validate_intervals({"a": [1, 5], "b": [5, 8]},
                               {"a": ("repo", "one"), "b": ("repo", "two")})

    def test_different_commit_adjacent(self):
        validate_intervals({"a": [1, 5], "b": [6, 8]},
                           {"a": ("repo", "one"), "b": ("repo", "two")})

    def test_historical_spelling(self):
        self.assertEqual(GROUPS["e8b04bea0d369e422cd6313981f1d51cbc4347b9"],
                         ("kuiper-belt", "Kuiper-belt", 18))
