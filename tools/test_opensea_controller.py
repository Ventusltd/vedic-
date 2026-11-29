"""Actual producer Git objects and independent Parquet queries; no network."""
import copy
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
import duckdb
import opensea_controller as c

ROOT = Path(os.environ.get("OPENSEA_PRODUCER", "."))
NOW = datetime(2026,11,29,23,tzinfo=timezone.utc)

@unittest.skipUnless("OPENSEA_PRODUCER" in os.environ, "dedicated pinned-producer workflow")
class Tests(unittest.TestCase):
    def test_status(self):
        s=c.execute(ROOT,now=NOW)
        self.assertEqual(s["verification"],"MANIFEST_ONLY")
        self.assertIsNone(s["command_id"])
        self.assertEqual(s["coverage"]["union"]["rows"],1835)
        self.assertEqual(s["freshness"],"WITHIN_7_DAY_POLICY")
    def test_all_actual(self):
        for region,n in (("union",1835),("hampshire",1364),("isle-of-wight",501)):
            with self.subTest(region=region):
                r=c.execute(ROOT,region,limit=3,now=NOW)
                self.assertEqual((r["matched"],r["returned"],r["truncated"]),(n,3,True))
                self.assertEqual(r["verification"],"PARQUET_VERIFIED")
    def test_independent(self):
        with tempfile.TemporaryDirectory() as d, duckdb.connect() as db:
            paths={}
            for region in sorted(c.REGIONS):
                path=Path(d)/(region+".parquet")
                path.write_bytes(c.read(ROOT,f"data/versions/{c.SNAPSHOT}/{region}.parquet",10_000_000))
                paths[region]=str(path)
            overlap=db.execute("SELECT count(*) FROM (SELECT osm_type,osm_id FROM read_parquet(?) INTERSECT SELECT osm_type,osm_id FROM read_parquet(?))",
                               [paths["hampshire"],paths["isle-of-wight"]]).fetchone()[0]
            self.assertEqual(overlap,30)
            feature,count=db.execute("SELECT seamark_type,count(*) FROM read_parquet(?) GROUP BY 1 ORDER BY 2 DESC,1 LIMIT 1",[paths["union"]]).fetchone()
            result=c.execute(ROOT,"union",feature,1,now=NOW)
            self.assertEqual(result["matched"],count)
            self.assertEqual(result["rows"][0]["seamark_type"],feature)
            unresolved=db.execute("SELECT count(*) FROM read_parquet(?) WHERE geometry_json IS NULL",[paths["union"]]).fetchone()[0]
            self.assertEqual(unresolved,5)
            self.assertEqual(result["geometry_states"]["relation_unresolved"],unresolved)
            print("ACTUAL_QUERY",feature,count,"overlap",overlap,"unresolved",unresolved)
    def test_pagination(self):
        a=c.execute(ROOT,"union",limit=4,now=NOW)
        b=c.execute(ROOT,"union",limit=2,offset=2,now=NOW)
        self.assertEqual(a["rows"][2:],b["rows"])
        self.assertEqual(c.execute(ROOT,"union",offset=1835,now=NOW)["query_state"],"PAGE_EXHAUSTED")
    def test_empty(self):
        self.assertEqual(c.execute(ROOT,"union","never_a_seamark_123",now=NOW)["query_state"],"NO_MATCH")
    def test_bad_request(self):
        for kw,code in (({"region":"world"},"UNKNOWN_REGION"),({"limit":0},"INVALID_LIMIT"),
                        ({"limit":101},"INVALID_LIMIT"),({"limit":True},"INVALID_LIMIT"),
                        ({"offset":-1},"INVALID_OFFSET"),({"feature":"light"},"INVALID_FEATURE"),
                        ({"region":"union","feature":"x' OR 1=1"},"INVALID_FEATURE")):
            with self.subTest(kw=kw),self.assertRaisesRegex(c.Refusal,code):
                c.execute(ROOT,**kw)
    def test_unavailable(self):
        with tempfile.TemporaryDirectory() as d,self.assertRaisesRegex(c.Refusal,"DATA_UNAVAILABLE"):
            c.execute(Path(d),now=NOW)
    def test_stale(self):
        self.assertEqual(c.execute(ROOT,now=datetime(2026,12,10,tzinfo=timezone.utc))["freshness"],"STALE")
    def test_corrupt(self):
        _,items,_=c.load(ROOT)
        with self.assertRaisesRegex(c.Refusal,"CORRUPT_ASSET"):
            c.validate_asset(b"not parquet",items["union"])
    def test_traversal_and_source(self):
        m,_,_=c.load(ROOT)
        for field,value,code in (("schema","bad","SOURCE_MISMATCH"),("snapshot","wrong","SOURCE_MISMATCH")):
            bad=copy.deepcopy(m);bad[field]=value
            with self.assertRaisesRegex(c.Refusal,code):c.validate_manifest(bad)
        for path in ("../union.parquet","https://example.com/union.parquet"):
            bad=copy.deepcopy(m);bad["union"]["parquet"]["path"]=path
            with self.assertRaisesRegex(c.Refusal,"UNSAFE_PATH"):c.validate_manifest(bad)
    def test_duplicate_and_geometry_mismatch(self):
        _,items,_=c.load(ROOT)
        with tempfile.TemporaryDirectory() as d, duckdb.connect() as db:
            raw=Path(d)/"actual.parquet"
            raw.write_bytes(c.read(ROOT,items["union"]["parquet"]["path"],10_000_000))
            for kind in ("duplicate","geometry"):
                path=Path(d)/(kind+".parquet")
                db.execute("CREATE OR REPLACE TABLE candidate AS SELECT * FROM read_parquet(?)",[str(raw)])
                if kind=="duplicate":
                    db.execute("INSERT INTO candidate SELECT * FROM candidate LIMIT 1")
                else:
                    db.execute("UPDATE candidate SET geometry_json=NULL WHERE geometry_state='resolved'")
                db.execute("COPY candidate TO '"+str(path)+"' (FORMAT PARQUET)")
                item=copy.deepcopy(items["union"])
                if kind=="duplicate":item["rows"]+=1
                with duckdb.connect() as verifier,self.assertRaisesRegex(c.Refusal,"IDENTITY_COUNTS" if kind=="duplicate" else "INVALID_RECORD"):
                    c.query(verifier,path,item)

if __name__=="__main__":
    unittest.main()
