"""enrich.py and review_page.py on small fixtures: proposals only, evidence-ranked, static page."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import enrich as E  # noqa: E402
import review_page as R  # noqa: E402

C40 = "c" * 40
UNITS = [
    {"unit_id": "u1", "repo": "ventus-grid-engine", "commit": C40, "path": "engine/geo-core.js",
     "name": "distanceKm", "params": ["a", "b"], "line_from": 10, "line_to": 30},
    {"unit_id": "u2", "repo": "gridatlas", "commit": C40, "path": "atlas/parts/202609040400-geo.js",
     "name": "distanceKm", "params": ["a", "b"], "line_from": 5, "line_to": 25},
    {"unit_id": "u3", "repo": "satnav", "commit": C40, "path": "src/nav.js",
     "name": "haversine", "params": ["a", "b"], "line_from": 1, "line_to": 20},
    {"unit_id": "u4", "repo": "engine", "commit": C40, "path": "x/drop.js",
     "name": "voltageDropPercent", "params": ["v", "n"], "line_from": 3, "line_to": 9},
    {"unit_id": "u5", "repo": "other", "commit": C40, "path": "y/drop.js",
     "name": "voltageDropPercent", "params": ["v", "n"], "line_from": 3, "line_to": 9},
    {"unit_id": "u6", "repo": "z1", "commit": C40, "path": "a.js", "name": "legality", "params": [],
     "line_from": 1, "line_to": 9},
    {"unit_id": "u7", "repo": "z2", "commit": C40, "path": "a.js", "name": "legality", "params": [],
     "line_from": 1, "line_to": 9},
]


def cand(cid, members, names, word, vedic="", units_found=(), fams=None, score=90.0):
    row = {"cluster_id": cid, "score": score, "size": len(members), "repos": ["r"], "n_repos": 2,
           "names": names, "suggested_word": word, "already_vedic": vedic,
           "capability_draft": "Great-circle <distance> & more", "units_found": list(units_found),
           "pure_share": 1.0, "import_hint": f"{UNITS[0]['repo']}/{UNITS[0]['path']}::distanceKm",
           "members": members, "rules_version": "test-rules", "state": "CANDIDATE",
           "sibling_clusters": []}
    if fams is not None:
        row["ms_families"] = fams
    return row


ELEMENTS = [
    {"key": "block:Gc", "number": 13, "symbol": "Gc", "category": "geodesy", "kind": "engine",
     "function_keys": ["family:80299"], "repos": ["Ventusltd/ventus-grid-engine"],
     "files": [{"repo": "Ventusltd/ventus-grid-engine", "path": "engine/geo-core.js", "commit": C40}]},
    {"key": "block:Ss", "number": 40, "symbol": "Ss", "category": "cartridges", "kind": "cartridge",
     "function_keys": [], "files": [{"repo": "Ventusltd/gridatlas", "path": "atlas/parts/202501010000-geo.js",
                                     "commit": C40}]},
    {"key": "block:Vd", "number": 50, "symbol": "Vd", "category": "network", "kind": "engine",
     "function_keys": ["family:7"], "files": []},
    {"key": "block:Hx", "number": 60, "symbol": "Hx", "category": "geodesy", "kind": "engine",
     "function_keys": ["family:9"], "files": []},
    {"key": "block:Dz", "number": 70, "symbol": "Dz", "category": "other", "kind": "auto",
     "function_keys": ["family:10"], "files": []},
]
FUNCTIONS = [{"key": "family:80299", "name": "distanceKm"}, {"key": "family:7", "name": "voltageDropPercent"},
             {"key": "family:9", "name": "haversineKm"}, {"key": "family:10", "name": "describe"}]
DICTIONARY = {"entries": [
    {"number": 1, "word": "MEASURE", "translation_ref": "geodesy:distanceKm", "inputs": ["coordinate_pair"],
     "output": "distance_km", "periodic_category": "geodesy", "periodic_block_candidate": "Vg"},
    {"number": 24, "word": "DROP", "translation_ref": "engine:voltage-drop:voltageDropVolts",
     "inputs": ["current_a", "length_m"], "output": "voltage_drop_record",
     "periodic_category": "electrical engineering", "periodic_block_candidate": "Unresolved"},
    {"number": 25, "word": "PERCENT", "translation_ref": "engine:voltage-drop:dropPercent",
     "inputs": ["drop_volts", "nominal_volts"], "output": "drop_percent",
     "periodic_category": "electrical engineering", "periodic_block_candidate": "Unresolved"},
    {"number": 3, "word": "VOLTAGE", "translation_ref": "geodesy:voltagesKv", "inputs": ["voltage_properties"],
     "output": "kilovolt_list", "periodic_category": "geodesy", "periodic_block_candidate": "Vg"},
]}


class EnrichTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        pq.write_table(pa.Table.from_pylist(UNITS), self.out / "units.parquet")
        pq.write_table(pa.Table.from_pylist([
            cand("c1", ["u1", "u2", "u3"], ["distanceKm", "haversineKm", "describe"], "MEASURE", "MEASURE", ["km"], [80299]),
            cand("c2", ["u4", "u5"], ["voltageDropPercent"], "PERCENT", "", ["v"], [], score=70.0),
            cand("c3", ["u6", "u7"], ["legality"], "LEGALITY", "", ["kv", "voltage"], [], score=50.0),
        ]), self.out / "candidates.parquet")
        cat = self.out / "catalogue"
        cat.mkdir()
        (cat / "elements.json").write_text(json.dumps(ELEMENTS))
        (cat / "functions.json").write_text(json.dumps(FUNCTIONS))
        self.elements = cat / "elements.json"
        self.dictionary = self.out / "dictionary.json"
        self.dictionary.write_text(json.dumps(DICTIONARY))

    def tearDown(self):
        self.tmp.cleanup()

    def rows(self):
        return {r["cluster_id"]: r for r in pq.read_table(self.out / "candidates.parquet").to_pylist()}

    def test_elements_keys_by_evidence(self):
        s = E.enrich(self.out, self.dictionary, self.elements, html=False)
        rows = self.rows()
        c1 = rows["c1"]
        # Family identity first, then the path-family (timestamp-masked) cartridge, then name only;
        # a one-piece name (describe) is too common to match an element by name.
        self.assertEqual(list(zip(c1["elements_keys"], c1["elements_evidence"])),
                         [("block:Gc", "family"), ("block:Ss", "path-family"), ("block:Hx", "name")])
        self.assertEqual(list(zip(rows["c2"]["elements_keys"], rows["c2"]["elements_evidence"])),
                         [("block:Vd", "name")])
        self.assertEqual(rows["c3"]["elements_keys"], [])
        self.assertEqual(s["candidates_with_elements"], 2)
        for r in rows.values():
            self.assertEqual(r["enrichment_state"], "PROPOSAL")
            self.assertEqual(r["state"], "CANDIDATE")

    def test_path_and_name_without_families(self):
        rows = [cand("c1", ["u1"], ["distanceKm"], "MEASURE")]
        pq.write_table(pa.Table.from_pylist(rows), self.out / "candidates.parquet")
        E.enrich(self.out, self.dictionary, self.elements, html=False)
        c1 = self.rows()["c1"]
        self.assertEqual(c1["elements_keys"][0], "block:Gc")
        self.assertEqual(c1["elements_evidence"][0], "path+name")

    def test_periodic_proposals(self):
        E.enrich(self.out, self.dictionary, self.elements, html=False)
        rows = self.rows()
        self.assertEqual((rows["c1"]["periodic_category_proposed"], rows["c1"]["periodic_block_proposed"]),
                         ("geodesy", "Vg"))
        self.assertIn("already_vedic MEASURE", rows["c1"]["periodic_basis"])
        # Nearest entries by name pieces; 'Unresolved' is never proposed as a block.
        self.assertEqual(rows["c2"]["periodic_category_proposed"], "electrical engineering")
        self.assertTrue(rows["c2"]["periodic_basis"].startswith("nearest #25 PERCENT"))
        self.assertNotEqual(rows["c2"]["periodic_block_proposed"], "Unresolved")
        # Unit terms alone (kv, voltage) are not enough: missing evidence stays empty.
        self.assertEqual(rows["c3"]["periodic_category_proposed"], "")
        self.assertEqual(rows["c3"]["periodic_basis"], "")

    def test_without_catalogue_and_rerun(self):
        E.enrich(self.out, self.dictionary, None, html=False)
        self.assertEqual(self.rows()["c1"]["elements_keys"], [])
        E.enrich(self.out, self.dictionary, self.elements, html=False)
        first = self.rows()
        E.enrich(self.out, self.dictionary, self.elements, html=False)
        self.assertEqual(first, self.rows())

    def test_review_page(self):
        E.enrich(self.out, self.dictionary, self.elements, html=True)
        page = (self.out / "candidates.html").read_text()
        self.assertIn("background:var(--bg)", page)
        for colour in ("#000", "#0b0e14", "#2f343d", "#fff", "#a6adbb", "#66ccff", "#00ffff"):
            self.assertIn(colour, page)
        self.assertNotIn("<script", page.lower())
        self.assertIn(f"https://github.com/Ventusltd/ventus-grid-engine/blob/{C40}/engine/geo-core.js#L10-L30",
                      page)
        self.assertIn("block:Gc (family)", page)
        self.assertIn("How to accept", page)
        self.assertIn("data/dictionary.json", page)
        self.assertIn("Great-circle &lt;distance&gt; &amp; more", page)  # escaped
        self.assertIn("ASSIGNED AT REVIEW", page)                         # no invented number
        # Same inputs, same page.
        again = R.render(pq.read_table(self.out / "candidates.parquet").to_pylist(),
                         {u["unit_id"]: u for u in UNITS}, {}, "Ventusltd")
        self.assertEqual(again, R.render(pq.read_table(self.out / "candidates.parquet").to_pylist(),
                                         {u["unit_id"]: u for u in UNITS}, {}, "Ventusltd"))

    def test_review_page_modular_star(self):
        rows = pq.read_table(self.out / "candidates.parquet").to_pylist()
        rows[0]["ms_families"], rows[0]["ms_lines"] = [80299], [1004, 2000]
        rows[0]["underground_url"] = R.UNDERGROUND % 1004
        ms = {"u1": {"unit_id": "u1", "ms_family": 80299, "ms_line": 1004}}
        page = R.render(rows, {u["unit_id"]: u for u in UNITS}, ms, "Ventusltd")
        self.assertIn("202609180205-underground/?line=1004", page)
        self.assertIn("family 80299", page)
        self.assertIn("1004, 2000", page)


if __name__ == "__main__":
    unittest.main()
