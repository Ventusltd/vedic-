#!/usr/bin/env python3
"""Join fingerprint units to Modular Star's permanent element and family numbers.

VEDIC reuses Modular Star identities and never renumbers them (docs/VEDIC-LANGUAGE.md, Invariants).
Modular Star (Ventusltd/stars, release `modular-star`, asset `modular.sqlite.gz`) stores every file
version as a tablet keyed by its git blob, and every function or class inside it as an element with
its first and last line (1-based, inclusive) and the numbered family of elements with the same logic.
A fingerprint unit carries the same blob and line range, so the join is exact:

    unit.blob = tablet.git_blob  and  tablet_element.first = unit.line_from
    (or, failing that, the element whose line range overlaps the unit's by at least --min-overlap)

Outputs, beside the inputs:
  out/units-modular.parquet   unit_id, ms_element, ms_family, ms_match ('exact', 'overlap' or 'none')
  out/candidates.parquet      rewritten with ms_families (list<int64>, most common first) and
                              ms_family_main (int64, null if none) added to each candidate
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


def run(db, out, min_overlap=0.8):
    t0 = time.time()
    units = pq.read_table(os.path.join(out, 'units.parquet'),
                          columns=['unit_id', 'blob', 'line_from', 'line_to']).to_pylist()
    summary = {'database': os.path.basename(db) if db else None, 'units': len(units), 'min_overlap': min_overlap}
    if not db or not os.path.isfile(db):
        summary.update({'joined': 0, 'note': 'no Modular Star database given; nothing joined'})
        json.dump(summary, open(os.path.join(out, 'modular-join-summary.json'), 'w'), indent=1)
        print(summary['note'])
        return summary
    elements = load_elements(db, {u['blob'] for u in units})
    rows, counts = [], collections.Counter()
    fam_of = {}
    for u in units:
        el, fam, how = match(u['line_from'], u['line_to'], elements.get(u['blob'], []), min_overlap)
        counts[how] += 1
        fam_of[u['unit_id']] = fam
        rows.append({'unit_id': u['unit_id'], 'ms_element': el, 'ms_family': fam, 'ms_match': how})
    pq.write_table(pa.Table.from_pylist(rows, schema=pa.schema([
        ('unit_id', pa.string()), ('ms_element', pa.int64()), ('ms_family', pa.int64()), ('ms_match', pa.string())])),
        os.path.join(out, 'units-modular.parquet'), compression='zstd')

    cpath = os.path.join(out, 'candidates.parquet')
    if os.path.isfile(cpath):
        cand = pq.read_table(cpath)
        fams, mains = [], []
        for members in cand.column('members').to_pylist():
            c = collections.Counter(fam_of.get(m) for m in members if fam_of.get(m) is not None)
            ordered = [f for f, _ in sorted(c.items(), key=lambda x: (-x[1], x[0]))]
            fams.append(ordered)
            mains.append(ordered[0] if ordered else None)
        for name in ('ms_families', 'ms_family_main'):
            if name in cand.column_names:
                cand = cand.drop_columns([name])
        cand = cand.append_column('ms_families', pa.array(fams, pa.list_(pa.int64())))
        cand = cand.append_column('ms_family_main', pa.array(mains, pa.int64()))
        pq.write_table(cand, cpath, compression='zstd')
        summary['candidates_with_family'] = sum(1 for m in mains if m is not None)
        summary['candidates'] = len(mains)
    summary.update({'joined': counts['exact'] + counts['overlap'], 'exact': counts['exact'],
                    'overlap': counts['overlap'], 'unmatched': counts['none'],
                    'runtime_s': round(time.time() - t0, 2)})
    json.dump(summary, open(os.path.join(out, 'modular-join-summary.json'), 'w'), indent=1)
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
