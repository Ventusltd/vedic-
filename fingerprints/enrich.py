#!/usr/bin/env python3
"""Attach Elements catalogue keys and a proposed Periodic Table category to fingerprint candidates.

Optional step after candidates.py (and after modular_join.py when a Modular Star database is at hand).
Everything it adds is a PROPOSAL for review, like the candidates themselves: nothing is accepted into
data/dictionary.json, and VEDIC reuses existing identities (Elements block keys, Modular Star family
numbers, the dictionary's periodic categories) without inventing or renumbering any.

Elements catalogue keys (Ventusltd/elements, catalogue/elements.json), strongest evidence first:
  family       the candidate's Modular Star families (ms_families, from modular_join.py) appear in the
               element's function_keys (`family:N`): identical logic, exact identity
  path+name    a member's repo and path equal one of the element's files and its name is one of the
               element's function names (catalogue/functions.json)
  path         a member's repo and path equal one of the element's files
  path-family  the same once a 20YYMMDD[hhmm] timestamp folder or prefix is masked in both paths
  name         a member name equals the name of one of the element's function_keys
               (names from catalogue/functions.json); names of one word piece are too common and skipped

Proposed periodic category, from the existing dictionary only:
  already_vedic   the category of the dictionary entry the candidate already matches by name
  nearest         otherwise a vote of the (up to) three dictionary entries whose word, translation_ref
                  name, inputs and output share most name pieces with the candidate's names, suggested
                  word and units found (Jaccard of singularised pieces, at least MIN_SIMILARITY, and at
                  least one shared piece from the names or word, not only unit terms); empty otherwise
Proposed periodic block: the already_vedic entry's block, else the nearest entries' block, else the
symbol of an element matched by family or path+name; never 'Unresolved', empty when unknown.

Columns added to out/candidates.parquet (rewritten; rerunning replaces them):
  elements_keys (list<string>), elements_evidence (list<string>, one per key),
  periodic_category_proposed, periodic_block_proposed, periodic_basis, enrichment_state = 'PROPOSAL'
Also writes out/enrich-summary.json and, unless --no-html, out/candidates.html (review_page.py).

Usage:
  python fingerprints/enrich.py --out fingerprints/out --dictionary data/dictionary.json \
    --elements ../elements/catalogue/elements.json
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys
import time

import pyarrow as pa
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from candidates import load_dictionary_entries, name_pieces, singular  # noqa: E402

STATE = "PROPOSAL"
MAX_KEYS = 8
MIN_SIMILARITY = 0.1
EVIDENCE_RANK = {"family": 0, "path+name": 1, "path": 2, "path-family": 3, "name": 4}
# Pieces too common in dictionary inputs/outputs to show likeness on their own.
WEAK = {"record", "result", "optional", "list", "and", "or", "the", "of", "to", "in", "with", "value",
        "data", "summary", "string", "object", "boolean", "callable", "null", "get", "set", "is", "has",
        "make", "compute", "calc", "calculate", "create", "build", "new", "from", "by", "for", "same",
        "unit", "type", "typed", "fn", "func", "util", "helper", "init", "update"}
TIMESTAMP = re.compile(r"20\d{6}(\d{4})?")
NEW_COLUMNS = (("elements_keys", pa.list_(pa.string())), ("elements_evidence", pa.list_(pa.string())),
               ("periodic_category_proposed", pa.string()), ("periodic_block_proposed", pa.string()),
               ("periodic_basis", pa.string()), ("enrichment_state", pa.string()))


def bare_repo(repo):
    return (repo or "").rsplit("/", 1)[-1]


def mask(path):
    return TIMESTAMP.sub("20YYMMDD", path or "")


def pieces_of(texts):
    out = set()
    for text in texts:
        for p in name_pieces(str(text or "")):
            if p.isalpha() and len(p) >= 2 and p not in WEAK:
                out.add(singular(p))
    return out


def load_elements(path, functions_path=None):
    """Elements catalogue entries plus a family-key -> function name map (if functions.json exists)."""
    if not path or not Path(path).is_file():
        return [], {}
    elements = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(elements, dict):
        elements = elements.get("elements", [])
    functions_path = Path(functions_path) if functions_path else Path(path).with_name("functions.json")
    names = {}
    if functions_path.is_file():
        for f in json.loads(functions_path.read_text(encoding="utf-8")):
            if f.get("key") and f.get("name"):
                names[f["key"]] = f["name"]
    return sorted(elements, key=lambda e: (e.get("number") or 0, e.get("key") or "")), names


class ElementIndex:
    def __init__(self, elements, function_names):
        self.by_key = {e["key"]: e for e in elements}
        self.by_family = defaultdict(set)
        self.by_path = defaultdict(set)
        self.by_masked = defaultdict(set)
        self.by_name = defaultdict(set)
        self.names_of = defaultdict(set)
        for e in elements:
            for fk in e.get("function_keys") or []:
                self.by_family[fk].add(e["key"])
                name = function_names.get(fk)
                if name:
                    self.names_of[e["key"]].add(name)
                if name and len({p for p in name_pieces(name) if p.isalpha()}) >= 2:
                    self.by_name[name].add(e["key"])
            for f in e.get("files") or []:
                repo, path = bare_repo(f.get("repo")), f.get("path") or ""
                self.by_path[(repo, path)].add(e["key"])
                self.by_masked[(repo, mask(path))].add(e["key"])

    def match(self, members, names, families):
        """[(key, evidence)]: strongest evidence first, then most members matched, then the most
        specific element (fewest files), then element number."""
        found, hits = {}, Counter()

        def add(keys, evidence):
            for k in keys:
                if k not in found or EVIDENCE_RANK[evidence] < EVIDENCE_RANK[found[k]]:
                    found[k] = evidence

        for fam in families or []:
            add(self.by_family.get(f"family:{fam}", ()), "family")
        for u in members:
            repo, path = bare_repo(u["repo"]), u["path"]
            exact = self.by_path.get((repo, path), set())
            add({k for k in exact if u.get("name") in self.names_of[k]}, "path+name")
            add(exact, "path")
            masked = self.by_masked.get((repo, mask(path)), set())
            add(masked, "path-family")
            hits.update(exact | masked)
        for n in names:
            add(self.by_name.get(n, ()), "name")
        ordered = sorted(found.items(), key=lambda kv: (
            EVIDENCE_RANK[kv[1]], -hits[kv[0]], len(self.by_key[kv[0]].get("files") or []),
            self.by_key[kv[0]].get("number") or 0, kv[0]))
        return ordered[:MAX_KEYS]


def entry_features(entry):
    ref = (entry.get("translation_ref") or "").rsplit(":", 1)[-1]
    return pieces_of([entry["word"], ref, entry.get("output") or ""] + list(entry.get("inputs") or []))


def propose_category(row, entries, features, by_word):
    """(category, block, basis) proposed from existing dictionary entries; '' where unknown."""
    if row.get("already_vedic") and row["already_vedic"] in by_word:
        e = by_word[row["already_vedic"]]
        block = e.get("periodic_block_candidate") or ""
        return (e.get("periodic_category") or "", "" if block == "Unresolved" else block,
                f"already_vedic {e['word']} (#{e.get('number')})")
    named = pieces_of(list(row.get("names") or [])[:3] + [row.get("suggested_word") or ""])
    mine = named | pieces_of(row.get("units_found") or [])
    scored = []
    for e in entries:
        theirs = features[id(e)]
        # Shared unit terms alone (kv, lat) say little about role: a name piece must be shared too.
        if not (named & theirs) or not e.get("periodic_category"):
            continue
        sim = len(mine & theirs) / len(mine | theirs)
        if sim >= MIN_SIMILARITY:
            scored.append((sim, e))
    scored.sort(key=lambda se: (-se[0], se[1].get("number") or 0))
    top = scored[:3]
    if not top:
        return "", "", ""
    votes = Counter()
    for sim, e in top:
        votes[e["periodic_category"]] += sim
    category = sorted(votes.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    block = next((e.get("periodic_block_candidate") for _, e in top
                  if e["periodic_category"] == category
                  and e.get("periodic_block_candidate") not in (None, "", "Unresolved")), "")
    basis = "nearest " + ", ".join(f"#{e.get('number')} {e['word']} {sim:.2f}" for sim, e in top)
    return category, block or "", basis


def enrich(out_dir, dictionary_path, elements_path=None, functions_path=None, html=True):
    started = time.time()
    out = Path(out_dir)
    cpath = out / "candidates.parquet"
    cand = pq.read_table(cpath)
    rows = cand.to_pylist()
    units = {u["unit_id"]: u for u in pq.read_table(out / "units.parquet",
                                                     columns=["unit_id", "repo", "path", "name"]).to_pylist()}
    entries = load_dictionary_entries(dictionary_path)
    features = {id(e): entry_features(e) for e in entries}
    by_word = {}
    for e in entries:
        by_word.setdefault(e["word"], e)
    elements, function_names = load_elements(elements_path, functions_path)
    index = ElementIndex(elements, function_names)

    added = {name: [] for name, _ in NEW_COLUMNS}
    evidence_counts = Counter()
    for row in rows:
        members = [units[m] for m in row["members"] if m in units]
        matched = index.match(members, row.get("names") or [], row.get("ms_families") or [])
        evidence_counts.update(ev for _, ev in matched)
        category, block, basis = propose_category(row, entries, features, by_word)
        strong = [k for k, ev in matched if ev in ("family", "path+name")]
        if not block and strong:
            symbol = index.by_key[strong[0]].get("symbol") or ""
            if symbol:
                block, basis = symbol, (basis + "; " if basis else "") + f"block from element {strong[0]}"
        values = {"elements_keys": [k for k, _ in matched], "elements_evidence": [ev for _, ev in matched],
                  "periodic_category_proposed": category, "periodic_block_proposed": block,
                  "periodic_basis": basis, "enrichment_state": STATE}
        for name, _ in NEW_COLUMNS:
            added[name].append(values[name])
            row[name] = values[name]
    for name, typ in NEW_COLUMNS:
        if name in cand.column_names:
            cand = cand.drop_columns([name])
        cand = cand.append_column(name, pa.array(added[name], typ))
    pq.write_table(cand, cpath, compression="zstd")

    summary = {
        "schema": "vedic-fingerprint-enrich-summary-v1",
        "state": STATE,
        "candidates": len(rows),
        "elements_catalogue": str(elements_path) if elements else None,
        "elements_loaded": len(elements),
        "function_names_loaded": len(function_names),
        "candidates_with_elements": sum(1 for k in added["elements_keys"] if k),
        "element_matches_by_evidence": dict(sorted(evidence_counts.items())),
        "candidates_with_category": sum(1 for c in added["periodic_category_proposed"] if c),
        "candidates_with_block": sum(1 for b in added["periodic_block_proposed"] if b),
        "runtime_seconds": round(time.time() - started, 3),
        "limits": [
            "Every added field is a proposal for review, never an accepted classification.",
            "Path and name matches show where code lives or what it is called, not that it is the same logic; "
            "only family matches (Modular Star) are identity.",
            "Categories come from name and unit likeness to existing dictionary entries, not from execution.",
        ],
    }
    (out / "enrich-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if html:
        import review_page
        review_page.write(out)
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=HERE / "out")
    ap.add_argument("--dictionary", type=Path, default=HERE.parent / "data" / "dictionary.json")
    ap.add_argument("--elements", type=Path, help="Elements catalogue elements.json (optional)")
    ap.add_argument("--functions", type=Path, help="catalogue functions.json (default: beside --elements)")
    ap.add_argument("--no-html", action="store_true", help="do not write out/candidates.html")
    a = ap.parse_args()
    s = enrich(a.out, a.dictionary, a.elements, a.functions, html=not a.no_html)
    print(json.dumps({k: v for k, v in s.items() if k != "limits"}, indent=2))


if __name__ == "__main__":
    main()
