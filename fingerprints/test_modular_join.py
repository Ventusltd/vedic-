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


def pack(nums):
    """Byte-for-byte what lib.mjs `pack` writes: Buffer.alloc(n * 4), writeUInt32LE(n, i * 4)."""
    b = bytearray(len(nums) * 4)
    for i, n in enumerate(nums):
        b[i * 4:i * 4 + 4] = n.to_bytes(4, 'little')
    return bytes(b)


B1_LINES = [1000 + i for i in range(50)]           # 50 physical lines
B2_LINES = [70000 + 3 * i for i in range(120)]     # 120 physical lines, not contiguous
B2_LINES[99] = 2**32 - 2                           # a large permanent number survives unsigned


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
    con.execute('UPDATE tablet SET lines = ? WHERE git_blob = ?', (pack(B1_LINES), 'b1'))
    con.execute('UPDATE tablet SET lines = ? WHERE git_blob = ?', (pack(B2_LINES), 'b2'))
    con.commit()
    con.close()


class ModularJoinTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = self.tmp.name
        pq.write_table(pa.Table.from_pylist([
            {'unit_id': 'u1', 'blob': 'b1', 'line_from': 5, 'line_to': 20,      # exact start
             'repo': 'r1', 'path': 'p1.js', 'name': 'distanceKm'},
            {'unit_id': 'u2', 'blob': 'b1', 'line_from': 31, 'line_to': 40,     # overlap 10/11
             'repo': 'r1', 'path': 'p1.js', 'name': 'initialBearingDeg'},
            {'unit_id': 'u3', 'blob': 'b2', 'line_from': 100, 'line_to': 115,   # exact, other blob, same family
             'repo': 'r2', 'path': 'p2.js', 'name': 'distanceKm'},
            {'unit_id': 'u4', 'blob': 'b1', 'line_from': 60, 'line_to': 70,     # nothing there, past the tablet
             'repo': 'r1', 'path': 'p1.js', 'name': 'x'},
            {'unit_id': 'u5', 'blob': 'zz', 'line_from': 1, 'line_to': 9,       # blob unknown to Modular Star
             'repo': 'r5', 'path': 'p.js', 'name': 'x'},
        ]), os.path.join(self.out, 'units.parquet'))
        pq.write_table(pa.Table.from_pylist([
            {'cluster_id': 'c1', 'members': ['u1', 'u3', 'u4'], 'import_hint': 'r2/p2.js::distanceKm'},
            {'cluster_id': 'c2', 'members': ['u5'], 'import_hint': 'r5/p.js::x'},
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

    def test_line_keys(self):
        self.assertEqual(mj.unpack(pack([1, 2**32 - 1, 7])), [1, 2**32 - 1, 7])
        self.assertEqual(mj.unpack(b''), [])
        s = mj.run(self.db, self.out)
        rows = {r['unit_id']: r for r in pq.read_table(os.path.join(self.out, 'units-modular.parquet')).to_pylist()}
        self.assertEqual(rows['u1']['ms_line'], 1004)          # file line 5 -> index 4
        self.assertEqual(rows['u2']['ms_line'], 1030)
        self.assertEqual(rows['u3']['ms_line'], 2**32 - 2)     # file line 100 -> index 99
        self.assertIsNone(rows['u4']['ms_line'])               # line 60 of a 50-line tablet
        self.assertIsNone(rows['u5']['ms_line'])
        self.assertEqual(s['units_with_line'], 3)
        cand = {r['cluster_id']: r for r in pq.read_table(os.path.join(self.out, 'candidates.parquet')).to_pylist()}
        self.assertEqual(cand['c1']['ms_lines'], [1004, 2**32 - 2])
        # The import_hint member (u3) is the top member.
        self.assertTrue(cand['c1']['underground_url'].endswith('202609180205-underground/?line=%d' % (2**32 - 2)))
        self.assertTrue(cand['c1']['underground_url'].startswith(
            'https://globalgrid2050.com/testcode/wafer-development-environment/'))
        self.assertEqual(cand['c2']['ms_lines'], [])
        self.assertEqual(cand['c2']['underground_url'], '')

    def test_at_most_five_lines(self):
        pq.write_table(pa.Table.from_pylist([
            {'unit_id': 'v%d' % i, 'blob': 'b2', 'line_from': i + 1, 'line_to': i + 9} for i in range(8)]),
            os.path.join(self.out, 'units.parquet'))
        pq.write_table(pa.Table.from_pylist([{'cluster_id': 'c', 'members': ['v%d' % i for i in range(8)]}]),
                       os.path.join(self.out, 'candidates.parquet'))
        mj.run(self.db, self.out)
        c = pq.read_table(os.path.join(self.out, 'candidates.parquet')).to_pylist()[0]
        self.assertEqual(c['ms_lines'], B2_LINES[:5])
        self.assertTrue(c['underground_url'].endswith('?line=%d' % B2_LINES[0]))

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
