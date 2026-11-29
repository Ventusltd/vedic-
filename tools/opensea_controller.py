"""Unadmitted, read-only OPENSEA candidate. No network or publication."""
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
import duckdb

COMMIT = "daaf41c53cdedf3489574f133d0182d6a6cccaba"
BLOB = "ce4521a1f3afe4ef733bb69cafa9e2a424508bf0"
SNAPSHOT = "46318265286-1"
WARNING = "Community reference data only; not for marine navigation."
COLS = dict(zip("osm_type osm_id osm_version seamark_type name tags_json geometry_json geometry_state member_json region".split(),
                "VARCHAR BIGINT INTEGER VARCHAR VARCHAR VARCHAR VARCHAR VARCHAR VARCHAR VARCHAR".split()))
REGIONS = {"isle-of-wight", "hampshire", "union"}

class Refusal(ValueError):
    pass

def need(condition, code):
    if not condition:
        raise Refusal(code)

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def git_blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()

def read(root, path, limit):
    # All reads come from the fixed local Git object, never an untrusted URL.
    try:
        size = int(subprocess.check_output(["git", "-C", str(root), "cat-file", "-s",
                                             COMMIT + ":" + path], timeout=10))
        need(0 < size <= limit, "ASSET_SIZE")
        return subprocess.check_output(["git", "-C", str(root), "show", COMMIT + ":" + path], timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Refusal("DATA_UNAVAILABLE") from exc

def timestamp(value):
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        need(t.tzinfo is not None, "INVALID_TIMESTAMP")
        return t
    except (AttributeError, ValueError) as exc:
        raise Refusal("INVALID_TIMESTAMP") from exc

def validate_manifest(m):
    need(m.get("schema") == "opensea.manifest.v1" and m.get("snapshot") == SNAPSHOT, "SOURCE_MISMATCH")
    need(m.get("crs") == "OGC:CRS84" and m.get("warning") == WARNING, "SOURCE_MISMATCH")
    need(m.get("licence") == "https://opendatacommons.org/licenses/odbl/1-0/" and
         m.get("attribution") == "© OpenStreetMap contributors", "SOURCE_MISMATCH")
    need(isinstance(m.get("regions"), list) and len(m["regions"]) == 2, "SOURCE_MISMATCH")
    items = {r["region"]: r for r in m["regions"]}
    items["union"] = m["union"]
    need(set(items) == REGIONS, "SOURCE_MISMATCH")
    timestamp(m["created_utc"])
    for name, item in items.items():
        a = item["parquet"]
        need(a["path"] == f"data/versions/{SNAPSHOT}/{name}.parquet", "UNSAFE_PATH")
        need(type(a["bytes"]) is int and 0 < a["bytes"] <= 10_000_000 and
             bool(re.fullmatch("[0-9a-f]{64}", a["sha256"])), "ASSET_METADATA")
        need(type(item["rows"]) is int and 0 < item["rows"] <= 100_000, "ROW_BUDGET")
        states = item["geometry_states"]
        need(all(k in {"resolved","relation_unresolved","missing_coordinates","antimeridian_unresolved","degenerate_line"} and
                 type(v) is int and v > 0 for k,v in states.items()) and sum(states.values()) == item["rows"], "STATE_COUNTS")
        if name != "union":
            timestamp(item["replication_timestamp"])
    return items

def load(root):
    raw = read(root, "data/current.json", 100_000)
    need(git_blob(raw) == BLOB, "MANIFEST_BLOB_MISMATCH")
    need(raw == read(root, f"data/versions/{SNAPSHOT}/manifest.json", 100_000), "SOURCE_MISMATCH")
    m = json.loads(raw)
    return m, validate_manifest(m), sha(raw)

def validate_asset(raw, item):
    a = item["parquet"]
    need(len(raw) == a["bytes"] and sha(raw) == a["sha256"], "CORRUPT_ASSET")

def query(db, path, item, feature=None, limit=20, offset=0):
    db.execute("CREATE TEMP TABLE marine AS SELECT * FROM read_parquet(?)", [str(path)])
    columns = {r[0]: r[1] for r in db.execute("DESCRIBE marine").fetchall()}
    need(columns == COLS, "SCHEMA_MISMATCH")
    n,u = db.execute("SELECT count(*),count(DISTINCT (osm_type,osm_id)) FROM marine").fetchone()
    need(n == item["rows"] and n == u, "IDENTITY_COUNTS")
    states = dict(db.execute("SELECT geometry_state,count(*) FROM marine GROUP BY 1").fetchall())
    need(states == item["geometry_states"], "STATE_COUNTS")
    invalid = db.execute("""SELECT count(*) FROM marine WHERE
        osm_type IS NULL OR osm_type NOT IN ('node','way','relation') OR osm_id IS NULL OR osm_id<=0
        OR osm_version IS NULL OR osm_version<1 OR seamark_type IS NULL OR seamark_type=''
        OR tags_json IS NULL OR region IS NULL OR region NOT IN ('hampshire','isle-of-wight')
        OR (geometry_json IS NULL) <> (geometry_state <> 'resolved')
        OR (osm_type='relation') <> (member_json IS NOT NULL)
        OR (osm_type='relation') <> (geometry_state='relation_unresolved')""").fetchone()[0]
    need(invalid == 0, "INVALID_RECORD")
    where = " WHERE seamark_type=?" if feature is not None else ""
    params = [feature] if feature is not None else []
    total = db.execute("SELECT count(*) FROM marine"+where,params).fetchone()[0]
    cursor = db.execute("SELECT osm_type,osm_id,osm_version,seamark_type,name,geometry_state,region FROM marine"+where+
                        " ORDER BY osm_type,osm_id LIMIT ? OFFSET ?",params+[limit,offset])
    names = [c[0] for c in cursor.description]
    rows = [dict(zip(names,r)) for r in cursor.fetchall()]
    return {"matched":total,"returned":len(rows),"offset":offset,"truncated":offset+len(rows)<total,
            "query_state":"NO_MATCH" if total==0 else ("PAGE_EXHAUSTED" if not rows else "MATCH"),
            "geometry_states":states,"rows":rows}

def execute(root, region=None, feature=None, limit=20, offset=0, now=None):
    need(region is None or region in REGIONS, "UNKNOWN_REGION")
    need(type(limit) is int and 1<=limit<=100, "INVALID_LIMIT")
    need(type(offset) is int and 0<=offset<=100_000, "INVALID_OFFSET")
    need(feature is None or (region is not None and isinstance(feature,str) and
         bool(re.fullmatch("[a-z0-9_]{1,80}",feature))), "INVALID_FEATURE")
    need(region is not None or (limit==20 and offset==0), "REGION_REQUIRED")
    m, items, digest = load(root)
    current = now or datetime.now(timezone.utc)
    sources = {r["region"]:r["replication_timestamp"] for r in m["regions"]}
    oldest = min(timestamp(t) for t in sources.values())
    age = current-oldest
    freshness = "FUTURE_SOURCE" if age < timedelta(0) else ("STALE" if age > timedelta(days=7) else "WITHIN_7_DAY_POLICY")
    result = {"schema":"vedic.opensea.candidate.v1","command":"OPENSEA","admission":"UNADMITTED",
              "command_id":None,"producer_commit":COMMIT,"manifest_blob":BLOB,"manifest_sha256":digest,
              "snapshot":SNAPSHOT,"scope":m["scope"],"crs":m["crs"],"attribution":m["attribution"],
              "licence":m["licence"],"warning":WARNING,"source_timestamps":sources,"freshness":freshness,
              "coverage":{k:{"rows":v["rows"],"geometry_states":v["geometry_states"]} for k,v in items.items()},
              "verification":"MANIFEST_ONLY"}
    if region is None:
        return result
    item = items[region]
    raw = read(root,item["parquet"]["path"],10_000_000)
    validate_asset(raw,item)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)/"verified.parquet"
        path.write_bytes(raw)
        with duckdb.connect(config={"memory_limit":"256MB","threads":"1"}) as db:
            result.update(query(db,path,item,feature,limit,offset))
    result.update(region=region,feature=feature,asset_sha256=sha(raw),verification="PARQUET_VERIFIED")
    return result

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--producer",type=Path,required=True)
    p.add_argument("--region",choices=sorted(REGIONS))
    p.add_argument("--feature")
    p.add_argument("--limit",type=int,default=20)
    p.add_argument("--offset",type=int,default=0)
    a = p.parse_args()
    try:
        print(json.dumps(execute(a.producer,a.region,a.feature,a.limit,a.offset),ensure_ascii=False,sort_keys=True))
    except Refusal as exc:
        print(json.dumps({"command":"OPENSEA","status":"REFUSED","reason":str(exc)}))
        raise SystemExit(2)

if __name__ == "__main__":
    main()
