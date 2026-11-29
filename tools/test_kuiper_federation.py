import json
import unittest
from pathlib import Path
from kuiper_federation import plan, project, reverse_key, reverse_source

ROOT = Path(__file__).resolve().parents[1]
PIN = "c" * 40
SRC = {"repo": "Ventusltd/example", "commit": "a"*40, "blob": "b"*40,
       "path": "src/a.py", "first": 2, "last": 4}


class FederationTests(unittest.TestCase):
    def setUp(self):
        self.t = {"records": [{"id": "example", "source": SRC}]}
        self.d = {"entries": [
            {"number": 1, "gg_id": "GG2050-VEDIC-000001", "word": "TEST", "translation_ref": "example"},
            {"number": 2, "gg_id": "GG2050-VEDIC-000002", "word": "TEST TWO", "source": SRC},
            {"number": 3, "gg_id": "GG2050-VEDIC-000003", "word": "COMPOSE", "components": ["GG2050-VEDIC-000001", "GG2050-VEDIC-000002"]}
        ]}
        _, req = plan(self.d, self.t)
        self.receipt = {"bodies": [{**r, "key": 100 + 5 + r["line"] - 1, "k0": 100,
            "lines_before": 5, "blob_lines": 8, "commit_lines_measured": 20,
            "commit_lines_wafer": 20, "wafer_row": 9, "repo_on_wafer": "example",
            "blob_at_path": r["blob"], "blob_matches_body": True, "verified": True,
            "on_wafer": True} for r in req]}

    def projection(self):
        return project(self.d, self.t, self.receipt, PIN)

    def test_real_dictionary(self):
        d, t = [json.loads((ROOT/p).read_bytes()) for p in ("data/dictionary.json", "data/translation-geodesy.json")]
        rows, req = plan(d, t)
        self.assertEqual(len(rows), len(d["entries"]))
        self.assertEqual(len(req), 2 * sum(r["source"] is not None for r in rows))
        self.assertEqual(len({r["id"] for r in req}), len(req))
        self.assertTrue(all(r["kuiper"]["state"] == "UNRESOLVED" for r in project(d,t)))

    def test_forward_reverse(self):
        rows = self.projection()
        self.assertEqual(rows[0]["kuiper"]["interval"], [106,108])
        self.assertEqual(reverse_key(rows, 107), [rows[0]["id"],rows[1]["id"]])
        self.assertEqual(reverse_key(rows, 109), [])
        self.assertEqual(reverse_source(rows, SRC["repo"],SRC["commit"],SRC["blob"],SRC["path"],2), [rows[0]["id"],rows[1]["id"]])
        self.assertEqual(reverse_source(rows, SRC["repo"],"f"*40,SRC["blob"],SRC["path"],2), [])
        self.assertIsNone(rows[2]["kuiper"]["interval"])

    def test_tamper(self):
        for field, value in (("blob_at_path","f"*40), ("key",999), ("repo_on_wafer","wrong"),
                             ("verified",False), ("commit_lines_measured",21), ("line",3), ("wafer_row",10)):
            with self.subTest(field=field):
                r = self.receipt["bodies"][0]
                old = r[field]
                r[field] = value
                self.assertIsNone(self.projection()[0]["kuiper"]["interval"])
                r[field] = old

    def test_missing(self):
        self.receipt["bodies"].pop(0)
        self.assertIsNone(self.projection()[0]["kuiper"]["interval"])

    def test_duplicate_receipt(self):
        self.receipt["bodies"].append(self.receipt["bodies"][0])
        with self.assertRaises(ValueError):
            self.projection()

    def test_no_pin(self):
        with self.assertRaises(ValueError):
            project(self.d,self.t,self.receipt)

    def test_conflict(self):
        self.d["entries"][0]["source"] = {**SRC,"blob":"f"*40}
        with self.assertRaises(ValueError):
            plan(self.d,self.t)

    def test_bad_dependency(self):
        self.d["entries"][0]["components"] = [self.d["entries"][2]["gg_id"]]
        with self.assertRaises(ValueError):
            plan(self.d,self.t)


if __name__ == "__main__":
    unittest.main()
