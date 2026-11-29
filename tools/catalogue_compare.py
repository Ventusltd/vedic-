"""Compare identical heterogeneous synthetic records; no permanent identities."""
import argparse
import csv
import json
import resource
import sqlite3
import statistics
import tempfile
from pathlib import Path
from time import perf_counter

import duckdb

DOMAINS = (
    ("measure distance", "geodesy", "range"),
    ("calculate voltage drop", "electrical", "loss"),
    ("calculate power factor", "electrical", "pf"),
    ("follow waypoints", "navigation", "route"),
    ("check firm capacity", "electrical", "capacity"),
    ("find nearby asset", "spatial", "vicinity"),
    ("verify source blob", "provenance", "sha"),
    ("measure polygon area", "geometry", "surface"),
    ("check gate arrival", "navigation", "entrance"),
    ("rank grid connections", "planning", "capacity"),
    ("calculate cable current", "electrical", "ampacity"),
    ("detect duplicate source", "provenance", "identity"),
)
# Exact AND tokens, not fuzzy or ranked relevance. Page two uses a keyset cursor.
QUERIES = [
    ("measure", 0), ("measure", 1000), ("calculate electrical", 0),
    ("power factor pf", 0), ("check capacity", 0), ("sector42 route", 0),
    ("verify sha", 0), ("voltgae", 0), ("absenttoken", 0),
    ("sector9 provenance", 5000), ("measure distance", 0),
]
LIMIT = 100

def fixture(i):
    word, domain, alias = DOMAINS[(i-1) % len(DOMAINS)]
    purpose = f"fixture sector{(i//len(DOMAINS))%997} band{i%17} {domain}"
    return i, word, purpose, alias, domain, f"{word} {purpose} {alias}"

def timed(fn):
    start = perf_counter()
    value = fn()
    return value, (perf_counter()-start)*1000

def search_test(query, expected):
    timings = []
    for (phrase, cursor), want in zip(QUERIES, expected):
        for _ in range(5):
            got, ms = timed(lambda: query(phrase, cursor))
            if got != want:
                raise ValueError(f"query mismatch: {phrase} after {cursor}")
            timings.append(ms)
    return {"checks":len(timings), "warm_p50_ms":round(statistics.median(timings),3),
            "warm_p95_ms":round(sorted(timings)[int(len(timings)*.95)-1],3)}

def sql_path(path):
    return "'" + str(path).replace("'", "''") + "'"

def benchmark(n, root):
    root.mkdir()
    csv_path = root/"fixture.csv"
    expected = [[] for _ in QUERIES]
    terms = [set(q.split()) for q,_ in QUERIES]
    with csv_path.open("w",newline="",encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["id","word","purpose","alias","domain","search"])
        for i in range(1,n+1):
            row = fixture(i)
            writer.writerow(row)
            tokens = set(row[-1].split())
            for j,(_, cursor) in enumerate(QUERIES):
                if i > cursor and len(expected[j]) < LIMIT and terms[j] <= tokens:
                    expected[j].append(i)
    results = {}
    path = root/"fixture.sqlite"
    def build_sqlite():
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE records(id INTEGER PRIMARY KEY, word TEXT, purpose TEXT, alias TEXT, domain TEXT, search TEXT)")
            db.execute("CREATE VIRTUAL TABLE lookup USING fts5(search)")
            db.executemany("INSERT INTO records VALUES(?,?,?,?,?,?)", (fixture(i) for i in range(1,n+1)))
            db.execute("INSERT INTO lookup(rowid,search) SELECT id,search FROM records")
    _, build = timed(build_sqlite)
    size = path.stat().st_size
    with sqlite3.connect(path) as db:
        def query(q,c):
            return [r[0] for r in db.execute("SELECT rowid FROM lookup WHERE lookup MATCH ? AND rowid > ? ORDER BY rowid LIMIT 100",(q,c))]
        got, first = timed(lambda:query(*QUERIES[0]))
        assert got == expected[0]
        stats = search_test(query,expected)
        def append():
            db.execute("INSERT INTO records VALUES(?,?,?,?,?,?)",(n+1,"uniqueappend","fixture","uniqueappend","test","uniqueappend"))
            db.execute("INSERT INTO lookup(rowid,search) VALUES(?,?)",(n+1,"uniqueappend"))
            db.commit()
        _, append_ms = timed(append)
        assert query("uniqueappend",0)==[n+1]
    results["sqlite_fts5"] = {"bytes":size,"build_ms":round(build,3),"first_connection_query_ms":round(first,3),"append_ms":round(append_ms,3),**stats}
    dp = root/"fixture.duckdb"
    with duckdb.connect(str(dp)) as db:
        db.execute("SET threads=1")
        def build_duck():
            db.execute("CREATE TABLE records AS SELECT * FROM read_csv(?, header=true, columns={'id':'BIGINT','word':'VARCHAR','purpose':'VARCHAR','alias':'VARCHAR','domain':'VARCHAR','search':'VARCHAR'})",[str(csv_path)])
            db.execute("CHECKPOINT")
        _, build = timed(build_duck)
    size = dp.stat().st_size
    def scan(db, relation, args, q,c):
        conditions = " AND ".join("contains(' ' || search || ' ', ?)" for _ in q.split())
        return [r[0] for r in db.execute(f"SELECT id FROM {relation} WHERE id > ? AND {conditions} ORDER BY id LIMIT 100",[*args,c,*[" "+w+" " for w in q.split()]]).fetchall()]
    with duckdb.connect(str(dp)) as db:
        db.execute("SET threads=1")
        query = lambda q,c:scan(db,"records",[],q,c)
        got, first = timed(lambda:query(*QUERIES[0]))
        assert got==expected[0]
        stats=search_test(query,expected)
        def append():
            db.execute("INSERT INTO records VALUES(?,?,?,?,?,?)",[n+1,"uniqueappend","fixture","uniqueappend","test","uniqueappend"])
            db.execute("CHECKPOINT")
        _,append_ms=timed(append)
        assert query("uniqueappend",0)==[n+1]
    results["duckdb_table"]={"bytes":size,"build_ms":round(build,3),"first_connection_query_ms":round(first,3),"append_ms":round(append_ms,3),**stats}
    part=root/"parts"
    part.mkdir()
    parquet=part/"000000.parquet"
    # Export the same original rows from the typed CSV; no appended record yet.
    with duckdb.connect() as db:
        db.execute("SET threads=1")
        def build_parquet():
            db.execute("COPY (SELECT * FROM read_csv(?, header=true, columns={'id':'BIGINT','word':'VARCHAR','purpose':'VARCHAR','alias':'VARCHAR','domain':'VARCHAR','search':'VARCHAR'}) ORDER BY id) TO " + sql_path(parquet) + " (FORMAT PARQUET, COMPRESSION ZSTD)",[str(csv_path)])
        _,build=timed(build_parquet)
    size=parquet.stat().st_size
    with duckdb.connect() as db:
        db.execute("SET threads=1")
        query=lambda q,c:scan(db,"read_parquet(?)",[str(part/"*.parquet")],q,c)
        got,first=timed(lambda:query(*QUERIES[0]))
        assert got==expected[0]
        stats=search_test(query,expected)
        def append():
            db.execute("COPY (SELECT ?::BIGINT AS id, 'uniqueappend' AS word, 'fixture' AS purpose, 'uniqueappend' AS alias, 'test' AS domain, 'uniqueappend' AS search) TO " + sql_path(part/"000001.parquet") + " (FORMAT PARQUET, COMPRESSION ZSTD)",[n+1])
        _,append_ms=timed(append)
        assert query("uniqueappend",0)==[n+1]
        assert db.execute("SELECT count(*),count(DISTINCT id) FROM read_parquet(?)",[str(part/"*.parquet")]).fetchone()==(n+1,n+1)
    results["parquet_duckdb_scan"]={"bytes":size,"build_ms":round(build,3),"first_connection_query_ms":round(first,3),"append_ms":round(append_ms,3),**stats}
    return {"rows":n,"engines":results,"expected_hit_counts_capped":[len(x) for x in expected],
            "peak_process_rss_kib_linux_cumulative":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sizes",nargs="+",type=int,default=[10000,100000,1000000])
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    if any(not 1<=n<=1000000 for n in a.sizes) or len(set(a.sizes))!=len(a.sizes):
        p.error("distinct sizes in 1..1000000")
    with tempfile.TemporaryDirectory() as tmp:
        result={"schema":"vedic.heterogeneous-catalogue-benchmark.v1","sqlite":sqlite3.sqlite_version,
                "duckdb":duckdb.__version__,"page_limit":LIMIT,"query_semantics":"exact AND tokens; keyset pagination; no fuzzy matching or ranking",
                "limitations":"Synthetic repeating vocabulary; warm process, not cold disk; Parquet append creates a new part; process RSS cumulative, not per backend; no public data or IDs.",
                "queries":QUERIES,"results":[benchmark(n,Path(tmp)/str(n)) for n in a.sizes]}
        with a.out.open("x",encoding="utf-8") as f:
            json.dump(result,f,indent=2)
        print(json.dumps(result,indent=2))
