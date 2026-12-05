"""modular_join.py: units meet Modular Star's permanent numbers exactly, never by guess."""
import os
import sqlite3
import sys
import tempfile
import unittest

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modular_join as mj  # noqa: E402


def make_db(path):
    con = sqlite3.connect(path)
    con.executescript('''
CREATE TABLE tablet(n INTEGER PRIMARY KEY AUTOINCREMENT, git_blob TEXT UNIQUE NOT NULL, lang TEXT, lines BLOB NOT NULL, issue TEXT);
CREATE TABLE family(n INTEGER PRIMARY KEY AUTOINCREMENT, sha BLOB UNIQUE NOT NULL, lang TEXT NOT NULL);
CREATE TABLE element(n INTEGER PRIMARY KEY AUTOINCREMENT, sha BLOB UNIQUE NOT NULL, family INTEGER NOT NULL, kind TEXT, needs TEXT, standalone INTEGER);
CREATE TABLE tablet_element(tablet INTEGER NOT NULL, element INTEGER NOT NULL, first INTEGER NOT NULL, last INTEGER NOT NULL, col0 INTEGER, col1 INTEGER, name TEXT, PRIMARY KEY(tablet, element, first));
INSERT INTO tablet(n, git_blob, lang, lines) VALUES (1, 'b1', 'js', x''), (2, 'b2', 'js', x'');
INSERT INTO family(n, sha, lang) VALUES (511, x'01', 'js'), (8770, x'02', 'js');
INSERT INTO element(n, sha, family) VALUES (10, x'0a', 511), (11, x'0b', 8770), (12, x'0c', 511);
INSERT INTO tablet_element VALUES (1, 10, 5, 20, 0, 0, 'distanceKm'), (1, 11, 30, 40, 0, 0, 'initialBearingDeg'),
                                  (2, 12, 100, 115, 0, 0, 'distanceKm');
''')
    con.commit()
    con.close()


class ModularJoinTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = self.tmp.name
        pq.write_table(pa.Table.from_pylist([
            {'unit_id': 'u1', 'blob': 'b1', 'line_from': 5, 'line_to': 20},     # exact start
            {'unit_id': 'u2', 'blob': 'b1', 'line_from': 31, 'line_to': 40},    # overlap 10/11
            {'unit_id': 'u3', 'blob': 'b2', 'line_from': 100, 'line_to': 115},  # exact, other blob, same family
            {'unit_id': 'u4', 'blob': 'b1', 'line_from': 60, 'line_to': 70},    # nothing there
            {'unit_id': 'u5', 'blob': 'zz', 'line_from': 1, 'line_to': 9},      # blob unknown to Modular Star
        ]), os.path.join(self.out, 'units.parquet'))
        pq.write_table(pa.Table.from_pylist([
            {'cluster_id': 'c1', 'members': ['u1', 'u3', 'u4']},
            {'cluster_id': 'c2', 'members': ['u5']},
        ]), os.path.join(self.out, 'candidates.parquet'))
        self.db = os.path.join(self.out, 'modular.sqlite')
        make_db(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_join(self):
        s = mj.run(self.db, self.out)
        self.assertEqual((s['exact'], s['overlap'], s['unmatched']), (2, 1, 2))
        rows = {r['unit_id']: r for r in pq.read_table(os.path.join(self.out, 'units-modular.parquet')).to_pylist()}
        self.assertEqual((rows['u1']['ms_element'], rows['u1']['ms_family'], rows['u1']['ms_match']), (10, 511, 'exact'))
        self.assertEqual((rows['u2']['ms_family'], rows['u2']['ms_match']), (8770, 'overlap'))
        self.assertIsNone(rows['u4']['ms_family'])
        cand = {r['cluster_id']: r for r in pq.read_table(os.path.join(self.out, 'candidates.parquet')).to_pylist()}
        self.assertEqual(cand['c1']['ms_families'], [511])
        self.assertEqual(cand['c1']['ms_family_main'], 511)
        self.assertEqual(cand['c2']['ms_families'], [])
        self.assertIsNone(cand['c2']['ms_family_main'])

    def test_rerun_is_idempotent(self):
        mj.run(self.db, self.out)
        first = pq.read_table(os.path.join(self.out, 'candidates.parquet')).to_pylist()
        mj.run(self.db, self.out)
        self.assertEqual(first, pq.read_table(os.path.join(self.out, 'candidates.parquet')).to_pylist())

    def test_low_overlap_is_not_a_match(self):
        self.assertEqual(mj.match(1, 100, [(90, 200, 1, 1)], 0.8), (None, None, 'none'))

    def test_without_database_nothing_is_joined(self):
        s = mj.run(None, self.out)
        self.assertEqual(s['joined'], 0)
        self.assertNotIn('ms_families', pq.read_table(os.path.join(self.out, 'candidates.parquet')).column_names)


if __name__ == '__main__':
    unittest.main()
