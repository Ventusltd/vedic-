"""Read-only federation of producer Stars identities and historical Spider edges.

No permanent IDs are allocated; the mutable release asset is identified by digest.
An absent occurrence is unresolved even if identical code is indexed elsewhere.
"""
import argparse
import hashlib
import json
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from combine_kuiper_replays import verify_baseline
from semantic_compiler import strict_json

ROOT = Path(__file__).resolve().parents[1]
ENGINE = "487ec7bd38dfa5aecb1c75da53b4a866ab2101cb"
WITNESS = "7c2a7b42905674fdcd3aa4bb50af14bc352a7747"
STARS = "fa4cc18ca196aa4f1f0386caebf35d95c48bb56e"
GRAPH_BLOB = "510e3ed0e2cef0bb6e2db308bdc91b0677a35070"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def blob_id(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], timeout=60)


def source_bytes(root, pin):
    require(pin["repo"].lower() == "ventusltd/ventus-grid-engine", "unexpected source repository")
    require(pin["commit"] in (ENGINE, WITNESS), "unexpected source revision")
    path = pin["path"]
    require(path in ("engine/v9-geodesy.js", "engine/v9-nearest-search.js"), "unexpected source path")
    data = git(root, "show", pin["commit"] + ":" + path)
    require(blob_id(data) == pin["blob"], "source blob mismatch")
    require(1 <= pin["first"] <= pin["last"] <= len(physical_lines(data)), "invalid source interval")
    return data


def physical_lines(data):
    # Match producer splitLines: LF only, retain line endings and no phantom final row.
    return [x + b"\n" for x in data.split(b"\n")[:-1]] + ([data.split(b"\n")[-1]] if data and not data.endswith(b"\n") else [])


def occurrence(db, pin, symbol, data):
    require(blob_id(data) == pin["blob"], "source blob mismatch")
    lines = physical_lines(data)
    require(1 <= pin["first"] <= pin["last"] <= len(lines), "invalid source interval")
    short = pin["repo"].split("/")[-1].lower()
    rows = db.execute("""
        SELECT o.repo,o.tablet,t.git_blob FROM occurrence o
        JOIN tablet t ON t.n=o.tablet
        WHERE lower(o.repo) IN (?,?) AND o.commit_sha=? AND o.path=?
    """, (pin["repo"].lower(), short, pin["commit"], pin["path"])).fetchall()
    require(len(rows) <= 1, "ambiguous occurrence")
    if not rows:
        return {"state": "OCCURRENCE_NOT_INDEXED", "source": pin}
    repo, tablet, blob = rows[0]
    require(blob == pin["blob"], "indexed occurrence blob mismatch")
    body = b"".join(lines[pin["first"]-1:pin["last"]])
    body_hash = digest(body)
    elements = db.execute("""
        SELECT e.n,e.family,lower(hex(e.sha)),te.name,e.needs
        FROM tablet_element te JOIN element e ON e.n=te.element
        WHERE te.tablet=? AND te.first=? AND te.last=? AND te.name=?
    """, (tablet, pin["first"], pin["last"], symbol)).fetchall()
    require(len(elements) <= 1, "ambiguous element")
    if not elements:
        return {"state": "ELEMENT_NOT_INDEXED", "source": pin, "tablet_id": tablet}
    element, family, element_hash, name, needs = elements[0]
    require(element_hash == body_hash, "indexed element bytes mismatch")
    require(type(element) is int and element > 0 and type(family) is int and family > 0,
            "invalid producer identity")
    return {"state": "EXACT_OCCURRENCE", "source": pin, "producer_repo": repo,
            "tablet_id": tablet, "element_id": element, "family_id": family,
            "element_sha256": element_hash, "symbol": name,
            "needs": json.loads(needs) if needs is not None else None}


def verify_witness(db, root, operation):
    pin = operation["source"]
    witness = operation["stars_occurrence"]["same_blob_indexed_witness"]
    original = source_bytes(root, pin)
    later_pin = dict(pin, commit=witness["commit"])
    later = source_bytes(root, later_pin)
    require(pin["commit"] != later_pin["commit"] and original == later, "not a same-blob distinct revision")
    exact = occurrence(db, pin, operation["symbol"], original)
    indexed = occurrence(db, later_pin, operation["symbol"], later)
    require(indexed["state"] == "EXACT_OCCURRENCE", "historical witness unavailable")
    require(all(indexed[k] == witness[k] for k in
                ("tablet_id", "element_id", "family_id", "element_sha256")), "permanent witness identity changed")
    if exact["state"] == "EXACT_OCCURRENCE":
        require(all(exact[k] == indexed[k] for k in
                    ("tablet_id", "element_id", "family_id", "element_sha256")), "same bytes, inconsistent identity")
    return {"vedic_id": operation["vedic_id"], "exact": exact, "same_blob_witness": indexed,
            "distinct_commit_counterexample": pin["commit"] != later_pin["commit"]}


def verify_graph(graph, root):
    require(graph["schema"] == "vedic.static-spider.v1", "unexpected static graph schema")
    nodes = {n["id"]: n for n in graph["nodes"]}
    require(len(nodes) == len(graph["nodes"]), "duplicate graph node")
    for n in nodes.values():
        source_bytes(root, n["source"])
    for e in graph["edges"]:
        require(e["from"] in nodes and e["to"] in nodes, "dangling graph edge")
        pin = e["evidence"]
        data = source_bytes(root, pin)
        source = nodes[e["from"]]["source"]
        require(all(pin[k] == source[k] for k in ("repo","commit","path","blob")) and
                source["first"] <= pin["first"] <= pin["last"] <= source["last"], "edge outside caller")
        require(pin["contains"].encode() in b"".join(physical_lines(data)[pin["first"]-1:pin["last"]]),
                "stale edge evidence")
    require(any(e["from"] == "vedic:nearest" and e["to"] == "vedic:distanceKm" and
                e["type"] == "calls" for e in graph["edges"]), "missing dependency edge")
    return {"nodes_verified": len(nodes), "edges_verified": len(graph["edges"])}


def verify_producer_graph(raw):
    require(blob_id(raw) == GRAPH_BLOB, "producer graph blob mismatch")
    graph = strict_json(raw)
    require(graph["schema"] == "modular-star-graph.v1", "wrong producer graph schema")
    nodes = {n["id"] for n in graph["nodes"]}
    edges = [{"from": e["from"], "to": e["to"], "type": e["type"]} for e in graph["edges"]
             if e["from"] == "family:511" and
             (e["to"], e["type"]) in {("repo:Ventusltd/ventus-grid-engine","found-in"),
                                       ("engine:engine/v9-geodesy.js","canonical")}]
    require(len(edges) == 2 and all(e["from"] in nodes and e["to"] in nodes for e in edges),
            "missing or ambiguous producer edges")
    return {"producer_commit": STARS, "graph_sha256": digest(raw), "edges": edges,
            "scope": "producer static family relationships, not runtime admission"}


def execute_dependency(root, graph):
    nodes = {n["id"]: n for n in graph["nodes"]}
    # Copy exact, verified upstream bytes into an isolated ESM directory, not rewritten code.
    caller = source_bytes(root, nodes["vedic:nearest"]["source"])
    callee = source_bytes(root, nodes["vedic:distanceKm"]["source"])
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        (stage / "package.json").write_text('{"type":"module"}')
        (stage / "v9-nearest-search.js").write_bytes(caller)
        (stage / "v9-geodesy.js").write_bytes(callee)
        fixture = ROOT / "tools/spider_dependency_fixture.mjs"
        good = subprocess.run(["node", str(fixture), str(stage)], capture_output=True, text=True, timeout=30, check=True)
        result = strict_json(good.stdout.encode())
        require(result == {"comparisons": 5, "matched": 5}, "dependency comparisons failed")
        (stage / "v9-geodesy.js").unlink()
        bad = subprocess.run(["node", str(fixture), str(stage)], capture_output=True, text=True, timeout=30)
        require(bad.returncode != 0 and "ERR_MODULE_NOT_FOUND" in bad.stderr and
                "v9-geodesy.js" in bad.stderr, "missing dependency did not fail closed")
    return {**result, "missing_dependency_refused": True,
            "scope": "isolated historical source execution, not a live Atlas caller"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("engine", "stars-db", "stars-graph", "coverage", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    a = p.parse_args()
    coverage = strict_json(a.coverage.read_bytes())
    baseline = strict_json((ROOT / "tools/kuiper-checkpoint005.json").read_bytes())
    verify_baseline(coverage, baseline)
    require(baseline["verified_commands"] == 70, "wrong predecessor baseline")
    require(git(a.engine, "rev-parse", "HEAD").decode().strip() == ENGINE, "wrong engine checkout")
    bindings = (ROOT / "data/command-execution-bindings.json").read_bytes()
    graph_raw = (ROOT / "data/nearest-spider.json").read_bytes()
    graph = strict_json(graph_raw)
    operations = strict_json(bindings)["bindings"]["GG2050-VEDIC-000006"]["operations"]
    db_hash = file_digest(a.stars_db)
    db = sqlite3.connect(a.stars_db.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        identities = [verify_witness(db, a.engine, op) for op in operations]
    finally:
        db.close()
    require(file_digest(a.stars_db) == db_hash, "producer database changed during read")
    for op, identity in zip(operations, identities):
        require(coverage["intervals"][op["vedic_id"]][0] == op["kuiper"]["key"], "Kuiper identity drift")
        identity["kuiper_interval"] = coverage["intervals"][op["vedic_id"]]
    result = {"schema": "vedic.exact-federation-evidence.v1",
              "stars_database_sha256": db_hash, "bindings_sha256": digest(bindings),
              "coverage_sha256": file_digest(a.coverage), "static_graph_sha256": digest(graph_raw),
              "preserved_intervals": 70, "identities": identities,
              "exact_occurrences": sum(i["exact"]["state"] == "EXACT_OCCURRENCE" for i in identities),
              "producer_graph": verify_producer_graph(a.stars_graph.read_bytes()),
              "static_graph": verify_graph(graph, a.engine),
              "dependency_execution": execute_dependency(a.engine, graph),
              "state": "EVIDENCE_ONLY_NOT_ADMITTED"}
    with a.out.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
