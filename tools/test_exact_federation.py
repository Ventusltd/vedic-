import hashlib
import sqlite3
import unittest
from exact_federation import blob_id, occurrence, physical_lines

DATA = b"function sample() {\n return 1;\n}\n"
PIN = {"repo":"Ventusltd/ventus-grid-engine","commit":"a"*40,"path":"engine/v9-geodesy.js",
       "blob":blob_id(DATA),"first":1,"last":3}


class ExactFederationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
        CREATE TABLE occurrence(repo,commit_sha,path,tablet);
        CREATE TABLE tablet(n,git_blob);
        CREATE TABLE element(n,family,sha,needs);
        CREATE TABLE tablet_element(tablet,element,first,last,name);
        """)
        self.db.execute("INSERT INTO tablet VALUES(1,?)",(PIN["blob"],))
        self.db.execute("INSERT INTO element VALUES(2,3,?,?)",(hashlib.sha256(DATA).digest(),"[]"))
        self.db.execute("INSERT INTO tablet_element VALUES(1,2,1,3,'sample')")
        self.add(PIN["commit"])

    def tearDown(self):
        self.db.close()

    def add(self, commit, repo=PIN["repo"]):
        self.db.execute("INSERT INTO occurrence VALUES(?,?,?,1)",(repo,commit,PIN["path"]))

    def test_exact(self):
        result = occurrence(self.db,PIN,"sample",DATA)
        self.assertEqual((result["state"],result["element_id"],result["family_id"]),
                         ("EXACT_OCCURRENCE",2,3))

    def test_same_blob_not_occurrence(self):
        result = occurrence(self.db,dict(PIN,commit="b"*40),"sample",DATA)
        self.assertEqual(result["state"],"OCCURRENCE_NOT_INDEXED")
        self.assertNotIn("family_id",result)

    def test_ambiguous_occurrence(self):
        self.add(PIN["commit"],"ventus-grid-engine")
        with self.assertRaisesRegex(ValueError,"ambiguous occurrence"):
            occurrence(self.db,PIN,"sample",DATA)

    def test_wrong_blob(self):
        self.db.execute("UPDATE tablet SET git_blob='bad'")
        with self.assertRaisesRegex(ValueError,"indexed occurrence blob mismatch"):
            occurrence(self.db,PIN,"sample",DATA)

    def test_wrong_hash(self):
        self.db.execute("UPDATE element SET sha=X'00'")
        with self.assertRaisesRegex(ValueError,"element bytes mismatch"):
            occurrence(self.db,PIN,"sample",DATA)

    def test_wrong_bytes(self):
        with self.assertRaisesRegex(ValueError,"source blob mismatch"):
            occurrence(self.db,PIN,"sample",DATA+b"\n")

    def test_missing_element(self):
        self.db.execute("DELETE FROM tablet_element")
        self.assertEqual(occurrence(self.db,PIN,"sample",DATA)["state"],"ELEMENT_NOT_INDEXED")

    def test_ambiguous_element(self):
        self.db.execute("INSERT INTO tablet_element VALUES(1,2,1,3,'sample')")
        with self.assertRaisesRegex(ValueError,"ambiguous element"):
            occurrence(self.db,PIN,"sample",DATA)

    def test_physical_lines(self):
        self.assertEqual(physical_lines(b"a\r\nb\nc"),[b"a\r\n",b"b\n",b"c"])
        self.assertEqual(physical_lines(b"a\n"),[b"a\n"])
        self.assertEqual(physical_lines(b""),[])


if __name__ == "__main__":
    unittest.main()
