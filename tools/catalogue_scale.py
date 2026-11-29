"""Disposable synthetic FTS5 benchmark; no VEDIC identities or publication."""
import argparse
import json
import resource
import sqlite3
import statistics
import tempfile
from pathlib import Path
from time import perf_counter


def benchmark(n, root):
    path = root / f'fixture-{n}.sqlite'
    start = perf_counter()
    with sqlite3.connect(path) as db:
        db.execute('CREATE VIRTUAL TABLE command USING fts5(word, purpose, tokenize="unicode61")')
        db.executemany('INSERT INTO command(rowid,word,purpose) VALUES(?,?,?)',
                       ((i, f'measure sector{i % 1000}', f'fixture band{i % 17}') for i in range(1,n+1)))
        db.commit()
    build_s = perf_counter() - start
    size = path.stat().st_size
    sql = 'SELECT rowid FROM command WHERE command MATCH ? ORDER BY rowid LIMIT 100'
    queries = [(f'measure sector{k}', list(range(k or 1000, n+1, 1000))[:100]) for k in range(100)]
    start = perf_counter()
    with sqlite3.connect(path) as db:
        assert [r[0] for r in db.execute(sql, (queries[0][0],))] == queries[0][1]
        first_ms = (perf_counter()-start)*1000
        timings = []
        for q, expected in queries:
            t = perf_counter()
            actual = [r[0] for r in db.execute(sql, (q,))]
            timings.append((perf_counter()-t)*1000)
            assert actual == expected
        t = perf_counter()
        db.execute('INSERT INTO command(rowid,word,purpose) VALUES(?,?,?)', (n+1,'measure uniqueappend','fixture'))
        db.commit()
        update_ms = (perf_counter()-t)*1000
        assert [r[0] for r in db.execute(sql, ('uniqueappend',))] == [n+1]
    return {'synthetic_rows': n, 'bytes_before_append': size, 'build_s': round(build_s,3),
            'first_connection_query_ms': round(first_ms,3), 'warm_p50_ms': round(statistics.median(timings),3),
            'warm_p95_ms': round(sorted(timings)[94],3), 'append_ms': round(update_ms,3),
            'queries_checked': len(queries)+2, 'page_limit': 100,
            'process_peak_rss_kib_linux': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sizes', nargs='+', type=int, default=[10_000,100_000,1_000_000])
    args = p.parse_args()
    if any(not 1 <= n <= 1_000_000 for n in args.sizes):
        p.error('fixture sizes must be 1..1000000')
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps({'schema':'vedic.synthetic-search-benchmark.v1', 'sqlite':sqlite3.sqlite_version,
                          'results':[benchmark(n,Path(tmp)) for n in args.sizes]}, indent=2))


if __name__ == '__main__':
    main()
