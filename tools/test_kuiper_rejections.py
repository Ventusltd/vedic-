import unittest
from test_kuiper_federation import FederationTests


class FederationRejections(unittest.TestCase):
    def test_ambiguous_prefix(self):
        fixture = FederationTests()
        fixture.setUp()
        fixture.receipt["bodies"][0]["wafer_rows_same_sha12"] = [{"row":9,"repo":"example"},{"row":10,"repo":"example"}]
        self.assertIsNone(fixture.projection()[0]["kuiper"]["interval"])

    def test_duplicate_translation(self):
        fixture = FederationTests()
        fixture.setUp()
        fixture.t["records"].append(fixture.t["records"][0])
        with self.assertRaisesRegex(ValueError, "duplicate translation"):
            fixture.projection()
