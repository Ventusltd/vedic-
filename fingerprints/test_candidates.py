"""Offline tests for candidates.py on a small synthetic units table."""

import copy
import hashlib
import json
from pathlib import Path
import random
import sys
import tempfile
import unittest

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import candidates as C  # noqa: E402

RULES_PATH = Path(__file__).resolve().parent / "rules.json"


def minhash(seed):
    rng = random.Random(seed)
    return [rng.randrange(2**32) for _ in range(64)]


def near(values, changed, seed=99):
    """Copy of a MinHash with `changed` positions replaced (estimated Jaccard = 1 - changed/64)."""
    rng = random.Random(seed)
    out = list(values)
    for pos in rng.sample(range(64), changed):
        out[pos] = (out[pos] + 1 + rng.randrange(1000)) % 2**32
    return out


def unit(repo, name, mh, struct, line=1, **extra):
    uid = hashlib.sha256(f"{repo}@{'a' * 40}:src/{name}.js:{line}-{line + 9}".encode()).hexdigest()[:16]
    row = {
        "schema": "vedic-fingerprint-units-v1", "unit_id": uid, "repo": repo, "commit": "a" * 40,
        "path": f"src/{name}.js", "blob": "b" * 40, "lang": "javascript", "kind": "function",
        "name": name, "params": ["lat1", "lon1", "lat2", "lon2"], "line_from": line,
        "line_to": line + 9, "n_lines": 10, "n_tokens": 80, "exact_hash": "e" * 64,
        "struct_hash": struct, "minhash": mh, "doc": "", "calls": [], "unit_terms": ["km", "lat"],
        "side_effects": [], "pure": True,
    }
    row.update(extra)
    return row


HAV = minhash(1)
CLAMP = minhash(2)


def synthetic():
    rows = [
        # Exact group (same struct_hash) across three repos.
        unit("gridatlas", "distanceKm", HAV, "s-hav", doc="Great-circle distance in km. Uses haversine."),
        unit("satnav", "distanceKm", HAV, "s-hav", line=20),
        unit("engine", "haversine", HAV, "s-hav", line=40),
        # Near duplicate of the haversine group (60/64 equal -> 0.94).
        unit("pipelinenews", "distanceKm", near(HAV, 4), "s-hav2"),
        # Clamp group: three units, two repos, no doc, no unit terms.
        unit("gridatlas", "clampValue", CLAMP, "s-clamp", line=60, params=["v", "lo", "hi"], unit_terms=[]),
        unit("satnav", "clampValue", near(CLAMP, 2, 5), "s-clamp2", line=60, params=["v", "lo", "hi"], unit_terms=[]),
        unit("satnav", "clampValue", CLAMP, "s-clamp", line=80, params=["v", "lo", "hi"], unit_terms=[]),
        # Far from everything (only 50% equal to HAV): must stay separate.
        unit("engine", "distanceMiles", near(HAV, 32, 7), "s-far", line=90),
        # Stop names and too small units.
        unit("a", "main", minhash(3), "s-main"), unit("b", "main", minhash(3), "s-main"),
        unit("c", "main", minhash(3), "s-main"),
        unit("a", "tiny", minhash(4), "s-tiny", n_tokens=10), unit("b", "tiny", minhash(4), "s-tiny", n_tokens=10),
        unit("c", "tiny", minhash(4), "s-tiny", n_tokens=10),
        # Single-repo recurrence: fails min_repos.
        unit("solo", "solo", minhash(6), "s-solo", line=1), unit("solo", "solo", minhash(6), "s-solo", line=30),
        unit("solo", "solo", minhash(6), "s-solo", line=60),
        # Impure group: fails require_pure_share.
        *[unit(r, "fetchJson", minhash(8), "s-fetch", side_effects=["network"], pure=False)
          for r in ("a", "b", "c")],
        # Callers of distanceKm.
        unit("ui", "showRoute", minhash(10), "s-ui", calls=["distanceKm", "format"]),
    ]
    return rows


def write_units(rows, directory):
    path = Path(directory) / "units.parquet"
    pq.write_table(pa.Table.from_pylist(rows), path)
    return path


DICTIONARY = {"schema": "vedic.dictionary.v1", "entries": [
    {"number": 1, "word": "MEASURE", "translation_ref": "geodesy:distanceKm"},
    {"number": 2, "word": "ORIENT", "translation_ref": None},
    {"number": 3, "word": "OTHER", "translation_ref": "x:clampNumber"},
]}


class CandidatesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.rules = C.load_rules(RULES_PATH)
        self.dictionary = self.dir / "dictionary.json"
        self.dictionary.write_text(json.dumps(DICTIONARY))

    def tearDown(self):
        self.temp.cleanup()

    def run_pipeline(self, rows=None, rules=None):
        units = write_units(rows or synthetic(), self.dir)
        rules_path = RULES_PATH
        if rules is not None:
            rules_path = self.dir / "rules.json"
            rules_path.write_text(json.dumps(rules))
        out = self.dir / "out"
        summary = C.analyse(units, rules_path, self.dictionary, out, ledger=self.dir / "runs.tsv",
                            latest=self.dir / "LATEST.md")
        return summary, pq.read_table(out / "candidates.parquet").to_pylist()

    def by_name(self, rows):
        return {r["names"][0]: r for r in rows}

    def test_exact_and_near_clustering(self):
        _, rows = self.run_pipeline()
        found = self.by_name(rows)
        hav = found["distanceKm"]
        self.assertEqual(hav["size"], 4)  # 3 exact + 1 near duplicate
        self.assertEqual(hav["n_repos"], 4)
        self.assertEqual(hav["names"], ["distanceKm", "haversine"])
        self.assertEqual(found["clampValue"]["size"], 3)
        all_names = {n for r in rows for n in r["names"]}
        self.assertNotIn("distanceMiles", all_names)

    def test_gating_from_rules(self):
        _, rows = self.run_pipeline()
        names = {r["names"][0] for r in rows}
        self.assertNotIn("solo", names)       # min_repos
        self.assertNotIn("fetchJson", names)  # require_pure_share
        self.assertEqual(names, {"distanceKm", "clampValue"})
        rules = copy.deepcopy(self.rules)
        rules["candidate"]["min_units"] = 4
        _, rows = self.run_pipeline(rules=rules)
        self.assertEqual([r["names"][0] for r in rows], ["distanceKm"])
        rules["candidate"]["require_pure_share"] = 0.0
        rules["candidate"]["min_units"] = 3
        _, rows = self.run_pipeline(rules=rules)
        self.assertIn("fetchJson", {r["names"][0] for r in rows})

    def test_stop_names_and_min_tokens_excluded(self):
        summary, rows = self.run_pipeline()
        names = {n for r in rows for n in r["names"]}
        self.assertNotIn("main", names)
        self.assertNotIn("tiny", names)
        self.assertEqual(summary["units_dropped_stop_names"], 3)
        self.assertEqual(summary["units_dropped_below_min_tokens"], 3)
        is_stop = C.stop_matcher(self.rules)
        self.assertTrue(is_stop("__init__"))
        self.assertTrue(is_stop("testHaversine"))
        self.assertTrue(is_stop("onClick"))
        self.assertFalse(is_stop("distanceKm"))
        self.assertFalse(is_stop("testament"))

    def test_verb_suggestion(self):
        self.assertEqual(C.name_pieces("voltageDropVolts"), ["voltage", "drop", "volts"])
        self.assertEqual(C.name_pieces("parse_XMLHeader2"), ["parse", "xml", "header", "2"])
        cases = {"distanceKm": "MEASURE", "getBearing": "BEARING", "voltage_drop": "DROP",
                 "clampValue": "CLAMP", "kmToMiles": "CONVERT", "computeWidget": "WIDGET",
                 "get": ""}
        for name, word in cases.items():
            self.assertEqual(C.suggest_word(name, self.rules)[0], word, name)
        _, rows = self.run_pipeline()
        self.assertEqual(self.by_name(rows)["distanceKm"]["suggested_word"], "MEASURE")

    def test_already_vedic_and_drafts(self):
        _, rows = self.run_pipeline()
        found = self.by_name(rows)
        self.assertEqual(found["distanceKm"]["already_vedic"], "MEASURE")
        self.assertEqual(found["clampValue"]["already_vedic"], "")
        self.assertEqual(found["distanceKm"]["capability_draft"], "Great-circle distance in km.")
        self.assertTrue(found["clampValue"]["capability_draft"].startswith("Computes clamp value from v, lo, hi"))
        self.assertEqual(found["distanceKm"]["import_hint"].split("::")[-1], "distanceKm")
        self.assertEqual(found["distanceKm"]["state"], "CANDIDATE")
        self.assertEqual(found["distanceKm"]["rules_version"], self.rules["rules_version"])
        self.assertGreater(found["distanceKm"]["score"], found["clampValue"]["score"])
        for r in rows:
            self.assertTrue(0 <= r["score"] <= 100)

    def test_noise_filters(self):
        patterns = [__import__("re").compile(r, 2) for r in self.rules["doc_ignore_regex"]]
        self.assertEqual(C.useful_doc("Family #8770 · element #8770 · 40 places", patterns), "")
        self.assertEqual(C.useful_doc("── Geometry ──────────", patterns), "")
        self.assertEqual(C.useful_doc("Great-circle distance.", patterns), "Great-circle distance.")
        self.assertEqual(C.useful_terms(["amp", "km", "a"], self.rules), ["km"])
        one_repo = [unit("r1", "f", HAV, "s", line=i) for i in range(50)]
        spread = [unit(f"r{i}", "f", HAV, "s") for i in range(3)]
        rec = lambda m: C.score_parts(m, 0, False, self.rules)["recurrence"]
        self.assertEqual(rec(one_repo), rec(spread))

    def test_lsh_determinism_and_cluster_ids(self):
        rows = synthetic()
        _, first = self.run_pipeline(rows)
        shuffled = list(rows)
        random.Random(3).shuffle(shuffled)
        _, second = self.run_pipeline(shuffled)
        self.assertEqual(first, second)
        hav = self.by_name(first)["distanceKm"]
        expected = hashlib.sha256("\n".join(sorted(hav["members"])).encode()).hexdigest()[:12]
        self.assertEqual(hav["cluster_id"], expected)
        import numpy as np
        sig = np.array([HAV, near(HAV, 4), CLAMP], dtype=np.uint32)
        self.assertEqual(C.lsh_pairs(sig, 16, 4, 400), C.lsh_pairs(sig, 16, 4, 400))
        self.assertIn((0, 1), C.lsh_pairs(sig, 16, 4, 400))

    def test_runs_ledger_appended_once_per_run(self):
        self.run_pipeline()
        ledger = self.dir / "runs.tsv"
        lines = ledger.read_text().splitlines()
        self.assertEqual(lines[0].split("\t"), list(C.RUNS_HEADER))
        self.assertEqual(len(lines), 2)
        self.run_pipeline()
        lines = ledger.read_text().splitlines()
        self.assertEqual(len(lines), 3)
        fields = lines[2].split("\t")
        self.assertEqual(len(fields), len(C.RUNS_HEADER))
        self.assertEqual(fields[1], self.rules["rules_version"])
        self.assertTrue(fields[0].endswith("+00:00"))
        self.assertTrue((self.dir / "out" / "candidates.md").exists())
        summary = json.loads((self.dir / "out" / "clusters-summary.json").read_text())
        self.assertEqual(summary["rules_sha256"], C.sha256_file(RULES_PATH))

    # ---- v2: dictionary words, chain splitting, siblings
    def test_dictionary_word_preferred(self):
        entries = [
            {"number": 24, "word": "DROP", "translation_ref": "engine:voltage-drop:voltageDropVolts",
             "inputs": ["current_a", "length_m"], "output": "voltage_drop_record"},
            {"number": 25, "word": "PERCENT", "translation_ref": "engine:voltage-drop:dropPercent",
             "inputs": ["drop_volts", "nominal_volts"], "output": "drop_percent"},
        ]
        # Exact translation_ref name wins over the lexicon's first piece.
        self.assertEqual(C.suggest_word("dropPercent", self.rules, ["dropPercent"], entries)[0], "PERCENT")
        # Without an exact name, the entry whose ref/inputs/output share most pieces wins.
        self.assertEqual(C.suggest_word("percentDropVolts", self.rules, None, entries)[0], "PERCENT")
        self.assertEqual(C.suggest_word("voltage_drop", self.rules, None, entries)[0], "DROP")
        # One shared piece is not enough evidence.
        self.assertEqual(C.dictionary_word(["percentile"], entries), "")
        # Bare one-piece names do not identify an entry by name alone.
        self.assertEqual(C.dictionary_word(["apply"], [{"number": 1, "word": "FILTER PROJECTS",
                                                         "translation_ref": "x:apply"}]), "")
        # A leading verb names the action; later lexicon verbs are usually nouns.
        self.assertEqual(C.suggest_word("drawCircle", self.rules)[0], "PRESENT")
        self.assertEqual(C.suggest_word("getDrawCircle", self.rules)[0], "PRESENT")
        self.assertEqual(C.suggest_word("lossLoadFactor", self.rules)[0], "LOSS")
        self.assertEqual(C.suggest_word("heightStore", self.rules)[0], "HEIGHT")
        self.assertEqual(C.suggest_word("kmToMiles", self.rules)[0], "CONVERT")

    def test_chained_cluster_is_split(self):
        base = minhash(21)
        chain = []
        for step in range(7):  # each step changes 10 more positions: neighbours 0.84, two apart 0.69
            sig = list(base)
            for pos in range(10 * step):
                sig[pos] = (base[pos] + 7) % 2**32
            chain.append(sig)
        rows = [unit(f"r{i}", f"chain{i}", sig, f"s-chain{i}", line=1) for i, sig in enumerate(chain)]
        units = [dict(r) for r in rows]
        clusters, stats = C.cluster_units(sorted(units, key=lambda u: u["unit_id"]), self.rules)
        sizes = sorted(len(c) for c in clusters)
        self.assertEqual(stats["clusters_split"], 1)
        self.assertEqual(sizes, [2, 2, 3])
        loose = copy.deepcopy(self.rules)
        loose["cluster"]["split_margin"] = 1.0
        clusters, stats = C.cluster_units(sorted(units, key=lambda u: u["unit_id"]), loose)
        self.assertEqual([len(c) for c in clusters], [7])
        self.assertEqual(stats["clusters_split"], 0)

    def test_sibling_clusters(self):
        other = minhash(31)
        rows = synthetic() + [
            unit(r, "distanceKm", other, "s-other", line=200, params=["a", "b"]) for r in ("x1", "x2", "x3")]
        _, out = self.run_pipeline(rows)
        dist = [r for r in out if r["names"][0] == "distanceKm"]
        self.assertEqual(len(dist), 2)
        self.assertEqual(dist[0]["sibling_clusters"], [dist[1]["cluster_id"]])
        self.assertEqual(dist[1]["sibling_clusters"], [dist[0]["cluster_id"]])
        self.assertEqual(self.by_name(out)["clampValue"]["sibling_clusters"], [])
        # Same top name without a dictionary word: siblings too; a different vedic word: not.
        rows = synthetic() + [
            unit(r, "clampValue", other, "s-other", line=200, params=["a", "b"]) for r in ("x1", "x2", "x3")]
        _, out = self.run_pipeline(rows)
        clamps = [r for r in out if r["names"][0] == "clampValue"]
        self.assertEqual([len(r["sibling_clusters"]) for r in clamps], [1, 1])
        self.assertEqual(self.by_name(out)["distanceKm"]["sibling_clusters"], [])


if __name__ == "__main__":
    unittest.main()
