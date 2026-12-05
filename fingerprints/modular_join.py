#!/usr/bin/env python3
"""Join fingerprint units to Modular Star's permanent element and family numbers.

VEDIC reuses Modular Star identities and never renumbers them (docs/VEDIC-LANGUAGE.md, Invariants).
Modular Star (Ventusltd/stars, release `modular-star`, asset `modular.sqlite.gz`) stores every file
version as a tablet keyed by its git blob, and every function or class inside it as an element with
its first and last line (1-based, inclusive) and the numbered family of elements with the same logic.
A fingerprint unit carries the same blob and line range, so the join is exact:

    unit.blob = tablet.git_blob  and  tablet_element.first = unit.line_from
    (or, failing that, the element whose line range overlaps the unit's by at least --min-overlap)

Each tablet also stores `lines`: the permanent line number of every physical line of the file, packed
as unsigned 32-bit little-endian integers, 4 bytes per line, in file order (stars/modular-star/lib.mjs,
`pack`/`unpack`). A unit's first permanent line is therefore unpack(tablet.lines)[line_from - 1].

Outputs, beside the inputs:
  out/units-modular.parquet   unit_id, ms_element, ms_family, ms_match ('exact', 'overlap' or 'none'),
                              ms_line (int64, the unit's first permanent line number, null if unknown)
  out/candidates.parquet      rewritten with ms_families (list<int64>, most common first),
                              ms_family_main (int64, null if none), ms_lines (list<int64>: first line of
                              up to 5 members, in member order) and underground_url (the wafer's
                              underground reader at the top member's first line, '' if none)
  out/modular-join-summary.json

Without a database the script records that nothing was joined and leaves the candidates unchanged.
Fingerprint clusters may be wider than one family: Modular Star joins identical logic only, while
fingerprints also gather near copies. A cluster listing several families is the evidence of that.

Usage:
  gh release download modular-star --repo Ventusltd/stars --pattern modular.sqlite.gz --dir /tmp/ms
  gunzip /tmp/ms/modular.sqlite.gz
  python fingerprints/modular_join.py --db /tmp/ms/modular.sqlite --out fingerprints/out
"""
import argparse
import collections
import json
import os
import sqlite3
import struct
import time

import pyarrow as pa
import pyarrow.parquet as pq


def load_elements(db, blobs):
    """Map git_blob -> list of (first, last, element, family) for the blobs we need."""
    con = sqlite3.connect('file:%s?mode=ro' % db, uri=True)
    out = collections.defaultdict(list)
    blobs = sorted(blobs)
    for i in range(0, len(blobs), 500):
        chunk = blobs[i:i + 500]
        rows = con.execute(
            'SELECT t.git_blob, te.first, te.last, te.element, e.family '
            'FROM tablet t JOIN tablet_element te ON te.tablet = t.n JOIN element e ON e.n = te.element '
            'WHERE t.git_blob IN (%s)' % ','.join('?' * len(chunk)), chunk).fetchall()
        for blob, first, last, element, family in rows:
            out[blob].append((first, last, element, family))
    con.close()
    return out


UNDERGROUND = ('https://globalgrid2050.com/testcode/wafer-development-environment/'
               '202609180205-underground/?line=%d')
MAX_LINES_PER_CANDIDATE = 5


def unpack(blob):
    """Permanent line numbers of a tablet, exactly as lib.mjs unpacks them (uint32 little-endian)."""
    blob = bytes(blob or b'')
    n = len(blob) // 4
    return list(struct.unpack('<%dI' % n, blob[:n * 4]))


def load_lines(db, blobs):
    """Map git_blob -> list of permanent line numbers (index 0 = file line 1)."""
    con = sqlite3.connect('file:%s?mode=ro' % db, uri=True)
    out = {}
    blobs = sorted(blobs)
    for i in range(0, len(blobs), 500):
        chunk = blobs[i:i + 500]
        for blob, lines in con.execute('SELECT git_blob, lines FROM tablet WHERE git_blob IN (%s)'
                                       % ','.join('?' * len(chunk)), chunk):
            out[blob] = unpack(lines)
    con.close()
    return out


def first_line(lines, line_from):
    """Permanent number of 1-based file line `line_from`, or None when the tablet does not reach it."""
    if lines and 1 <= line_from <= len(lines):
        return lines[line_from - 1]
    return None


def match(unit_from, unit_to, elements, min_overlap):
    """Exact start line first; otherwise the largest overlap covering at least min_overlap of both."""
    exact = [e for e in elements if e[0] == unit_from]
    if exact:
        best = min(exact, key=lambda e: (abs(e[1] - unit_to), e[2]))
        return best[2], best[3], 'exact'
    best, best_share = None, 0.0
    for first, last, element, family in elements:
        ov = min(last, unit_to) - max(first, unit_from) + 1
        if ov <= 0:
            continue
        share = min(ov / (last - first + 1), ov / (unit_to - unit_from + 1))
        if share > best_share or (share == best_share and best and element < best[2]):
            best, best_share = (first, last, element, family), share
    if best and best_share >= min_overlap:
        return best[2], best[3], 'overlap'
    return None, None, 'none'


def write_summary(out, summary):
    with open(os.path.join(out, 'modular-join-summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=1)


def run(db, out, min_overlap=0.8):
    t0 = time.time()
    path = os.path.join(out, 'units.parquet')
    cols = ['unit_id', 'blob', 'line_from', 'line_to']
    have = pq.read_schema(path).names
    cols += [c for c in ('repo', 'path', 'name') if c in have]
    units = pq.read_table(path, columns=cols).to_pylist()
    summary = {'database': os.path.basename(db) if db else None, 'units': len(units), 'min_overlap': min_overlap}
    if not db or not os.path.isfile(db):
        summary.update({'joined': 0, 'note': 'no Modular Star database given; nothing joined'})
        write_summary(out, summary)
        print(summary['note'])
        return summary
    elements = load_elements(db, {u['blob'] for u in units})
    tablet_lines = load_lines(db, {u['blob'] for u in units})
    rows, counts = [], collections.Counter()
    fam_of, line_of, hint_of = {}, {}, {}
    for u in units:
        el, fam, how = match(u['line_from'], u['line_to'], elements.get(u['blob'], []), min_overlap)
        counts[how] += 1
        fam_of[u['unit_id']] = fam
        line_of[u['unit_id']] = first_line(tablet_lines.get(u['blob']), u['line_from'])
        hint_of[u['unit_id']] = '%s/%s::%s' % (u.get('repo'), u.get('path'), u.get('name'))
        rows.append({'unit_id': u['unit_id'], 'ms_element': el, 'ms_family': fam, 'ms_match': how,
                     'ms_line': line_of[u['unit_id']]})
    pq.write_table(pa.Table.from_pylist(rows, schema=pa.schema([
        ('unit_id', pa.string()), ('ms_element', pa.int64()), ('ms_family', pa.int64()), ('ms_match', pa.string()),
        ('ms_line', pa.int64())])),
        os.path.join(out, 'units-modular.parquet'), compression='zstd')

    cpath = os.path.join(out, 'candidates.parquet')
    if os.path.isfile(cpath):
        cand = pq.read_table(cpath)
        hints = (cand.column('import_hint').to_pylist() if 'import_hint' in cand.column_names
                 else [None] * cand.num_rows)
        fams, mains, ms_lines, urls = [], [], [], []
        for members, hint in zip(cand.column('members').to_pylist(), hints):
            c = collections.Counter(fam_of.get(m) for m in members if fam_of.get(m) is not None)
            ordered = [f for f, _ in sorted(c.items(), key=lambda x: (-x[1], x[0]))]
            fams.append(ordered)
            mains.append(ordered[0] if ordered else None)
            with_line = [m for m in members if line_of.get(m) is not None]
            ms_lines.append([line_of[m] for m in with_line[:MAX_LINES_PER_CANDIDATE]])
            # Top member: the import_hint member when it has a line, else the first member that has one.
            top = next((m for m in with_line if hint and hint_of.get(m) == hint), None)
            top = top or (with_line[0] if with_line else None)
            urls.append(UNDERGROUND % line_of[top] if top else '')
        for name in ('ms_families', 'ms_family_main', 'ms_lines', 'underground_url'):
            if name in cand.column_names:
                cand = cand.drop_columns([name])
        cand = cand.append_column('ms_families', pa.array(fams, pa.list_(pa.int64())))
        cand = cand.append_column('ms_family_main', pa.array(mains, pa.int64()))
        cand = cand.append_column('ms_lines', pa.array(ms_lines, pa.list_(pa.int64())))
        cand = cand.append_column('underground_url', pa.array(urls, pa.string()))
        pq.write_table(cand, cpath, compression='zstd')
        summary['candidates_with_family'] = sum(1 for m in mains if m is not None)
        summary['candidates_with_line'] = sum(1 for u in urls if u)
        summary['candidates'] = len(mains)
    summary['units_with_line'] = sum(1 for v in line_of.values() if v is not None)
    summary.update({'joined': counts['exact'] + counts['overlap'], 'exact': counts['exact'],
                    'overlap': counts['overlap'], 'unmatched': counts['none'],
                    'runtime_s': round(time.time() - t0, 2)})
    write_summary(out, summary)
    print(json.dumps(summary))
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--db', help='path to modular.sqlite (unzipped)')
    ap.add_argument('--out', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'out'))
    ap.add_argument('--min-overlap', type=float, default=0.8)
    a = ap.parse_args()
    run(a.db, a.out, a.min_overlap)


if __name__ == '__main__':
    main()
