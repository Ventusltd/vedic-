"""Unit tests for fingerprints/extract.py. No network, no clones.

Run from the repo root: python -m unittest discover -s fingerprints -p 'test_*.py'
"""
import os
import sys
import textwrap
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extract as X  # noqa: E402

PY = textwrap.dedent('''\
    import os


    def haversine_km(lat1, lon1, lat2, lon2):
        """Great-circle distance in km."""
        r = 6371.0
        d = (lat2 - lat1) ** 2 + (lon2 - lon1) ** 2
        return r * d ** 0.5


    # a cable
    class Cable:
        def __init__(self, voltage_kv, length_m):
            self.voltage_kv = voltage_kv
            self.length_m = length_m

        async def save(self, path):
            with open(path, "w") as fh:
                fh.write(f"{self.voltage_kv} kV {self.length_m}")
            print("saved", path)
    ''')

JS = textwrap.dedent('''\
    // Add two numbers
    function add(a, b) {
      const s = a + b;
      return s;
    }

    class Meter {
      constructor(kw) {
        this.kw = kw;
        this.x = 1;
      }
      static async read(url, opts) {
        const r = await fetch(url, opts);
        return r.json();
      }
    }

    const scale = (x, k) => {
      const y = x * k;
      return y;
    };

    const tidy = s =>
      s.trim().toLowerCase()
        .replace(/\\s+/g, " ");
    ''')

LONG_JS = textwrap.dedent('''\
    function cableLoss(currentA, resistanceOhm, lengthKm, cores, temp) {
      let total = 0;
      for (let i = 0; i < cores; i++) {
        const r = resistanceOhm * lengthKm * (1 + 0.004 * (temp - 20));
        const loss = currentA * currentA * r;
        total += loss;
        if (total > 1000) {
          total = total / 2;
        }
      }
      const out = { total: total, perCore: total / cores, lengthKm: lengthKm };
      if (out.perCore < 0) {
        return null;
      }
      return out;
    }
    ''')


def by_name(rows):
    return {(r['kind'], r['name']): r for r in rows}


class PythonUnits(unittest.TestCase):
    def setUp(self):
        self.rows = by_name(X.py_rows(PY))

    def test_detection_and_ranges(self):
        f = self.rows[('function', 'haversine_km')]
        self.assertEqual((f['line_from'], f['line_to']), (4, 8))
        self.assertEqual(f['params'], ['lat1', 'lon1', 'lat2', 'lon2'])
        self.assertEqual(f['doc'], 'Great-circle distance in km.')
        c = self.rows[('class', 'Cable')]
        self.assertEqual((c['line_from'], c['line_to']), (12, 20))
        self.assertEqual(c['doc'], 'a cable')
        m = self.rows[('method', 'save')]
        self.assertEqual((m['line_from'], m['line_to']), (17, 20))
        self.assertIn(('method', '__init__'), self.rows)

    def test_terms_effects_calls(self):
        f = self.rows[('function', 'haversine_km')]
        for t in ('lat', 'lon', 'km', 'haversine'):
            self.assertIn(t, f['unit_terms'])
        self.assertEqual(f['side_effects'], [])
        m = self.rows[('method', 'save')]
        self.assertEqual(m['side_effects'], ['console', 'filesystem'])
        self.assertIn('kv', m['unit_terms'])
        self.assertIn('fh.write', m['calls'])
        self.assertIn('open', m['calls'])

    def test_renamed_copy(self):
        a = X.py_rows('def f(x, y):\n    t = x * y + 1\n    return t - x\n')[0]
        b = X.py_rows('def g(p, q):\n    z = p * q + 1\n    return z - p\n')[0]
        self.assertEqual(a['struct'], b['struct'])
        self.assertNotEqual(a['exact_hash'], b['exact_hash'])

    def test_whitespace_comment_only(self):
        a = X.py_rows('def f(x, y):\n    t = x*y + 1\n    return t - x\n')[0]
        b = X.py_rows('def f(x,   y):  # hi\n    # note\n    t = x * y+1\n\n    return t - x\n')[0]
        self.assertEqual(a['exact_hash'], b['exact_hash'])

    def test_fstring_is_one_str(self):
        r = X.py_rows('def f(a):\n    s = f"{a:>{3}} x {a!r}"\n    return s + "k"\n')[0]
        self.assertEqual(r['struct'].count('STR'), 2)


class JavaScriptUnits(unittest.TestCase):
    def setUp(self):
        self.rows = by_name(X.js_rows(JS))

    def test_detection_and_ranges(self):
        f = self.rows[('function', 'add')]
        self.assertEqual((f['line_from'], f['line_to'], f['params']), (2, 5, ['a', 'b']))
        self.assertEqual(f['doc'], 'Add two numbers')
        c = self.rows[('class', 'Meter')]
        self.assertEqual((c['line_from'], c['line_to']), (7, 16))
        m = self.rows[('method', 'read')]
        self.assertEqual((m['line_from'], m['line_to'], m['params']), (12, 15, ['url', 'opts']))
        self.assertEqual(m['side_effects'], ['network'])
        self.assertIn('fetch', m['calls'])
        self.assertIn('r.json', m['calls'])
        k = self.rows[('method', 'constructor')]
        self.assertEqual((k['line_from'], k['line_to']), (8, 11))
        a = self.rows[('arrow', 'scale')]
        self.assertEqual((a['line_from'], a['line_to'], a['params']), (18, 21, ['x', 'k']))
        e = self.rows[('arrow', 'tidy')]
        self.assertEqual((e['line_from'], e['line_to'], e['params']), (23, 25, ['s']))
        self.assertIn('kw', c['unit_terms'])

    def test_templates_and_regex_do_not_break_braces(self):
        src = textwrap.dedent('''\
            function tricky(a) {
              const t = `x ${a + "}"} y ${ {k: `}${1}`}.k } }`;
              const r = /[}{]+\\/}/g;
              const d = a / 2 / 3;
              return t.replace(r, "{") + d;
            }
            function after(b) {
              return b + 1 + 2 + 3 + 4;
            }
            ''')
        rows = by_name(X.js_rows(src))
        self.assertEqual((rows[('function', 'tricky')]['line_from'], rows[('function', 'tricky')]['line_to']), (1, 6))
        self.assertEqual((rows[('function', 'after')]['line_from'], rows[('function', 'after')]['line_to']), (7, 9))

    def test_renamed_copy_and_whitespace(self):
        a = X.js_rows('function f(x, y) {\n  const t = x * y + 1;\n  return t - x;\n}\n')[0]
        b = X.js_rows('function g(p, q) {\n  const z = p * q + 1;\n  return z - p;\n}\n')[0]
        c = X.js_rows('function f(x,y){ /* c */\n  const t = x*y+1; // n\n\n  return t-x;\n}\n')[0]
        self.assertEqual(a['struct'], b['struct'])
        self.assertNotEqual(a['exact_hash'], b['exact_hash'])
        self.assertEqual(a['exact_hash'], c['exact_hash'])

    def test_html_script_offsets(self):
        html = textwrap.dedent('''\
            <!doctype html>
            <html><head>
            <script type="application/ld+json">{"a": 1}</script>
            <script src="x.js"></script>
            </head><body>
            <script>
            function boot(el) {
              document.getElementById(el).innerHTML = "hi";
              return Date.now();
            }
            </script></body></html>
            ''')
        rows, n = X.html_rows(html)
        self.assertEqual(n, 1)
        r = by_name(rows)[('function', 'boot')]
        self.assertEqual((r['line_from'], r['line_to']), (7, 10))
        self.assertEqual(r['side_effects'], ['dom', 'time'])

    def test_tokenizer_failure_skips_file(self):
        for bad in ('function f() {\n  const s = "unterminated;\n}\n', 'function f() { /* never closed\n',
                    'const t = `open ${ x\n'):
            with self.assertRaises(X.TokenizeFailure):
                X.js_rows(bad)
            rows, kind = None, None
            try:
                rows, kind = X.file_rows('a.js', bad)
            except X.TokenizeFailure:
                pass  # main() counts this and moves on
            self.assertIsNone(rows)

    def test_process_files_counts_failures(self):
        import collections
        skipped = collections.Counter()
        files = [{'repo': 'r', 'commit': '0' * 40, 'blob': '1' * 40, 'path': p, 'lines': t.split('\n')}
                 for p, t in (('bad.js', 'x = "oops\nfunction g() {'), ('bad.py', 'def f(:\n  pass'),
                              ('good.js', JS), ('good.py', PY))]
        rows, kinds, n_lines = X.process_files(files, skipped)
        self.assertEqual(skipped['javascript tokenizer failure'], 1)
        self.assertEqual(skipped['python syntax or tokenize error'], 1)
        self.assertEqual(sorted({r['path'] for r in rows}), ['good.js', 'good.py'])


class MinHash(unittest.TestCase):
    def test_deterministic_and_known(self):
        s = ['function', 'ID', '(', 'ID', ')', '{', 'return', 'ID', ';', '}']
        a, b = X.minhash(s), X.minhash(list(s))
        self.assertEqual(len(a), 64)
        self.assertEqual(a.dtype.name, 'uint32')
        self.assertEqual(a.tolist(), b.tolist())
        self.assertEqual(X.minhash(['a', 'b']).tolist(), X.minhash(['a', 'b']).tolist())

    def test_near_copy_high_unrelated_low(self):
        base = X.js_rows(LONG_JS)[0]
        near_src = LONG_JS.replace('        total = total / 2;\n', '        total = total / 2;\n        console.log(total);\n')
        near = X.js_rows(near_src)[0]
        other = by_name(X.py_rows(PY))[('class', 'Cable')]
        ja = X.jaccard(X.minhash(base['struct']), X.minhash(near['struct']))
        jb = X.jaccard(X.minhash(base['struct']), X.minhash(other['struct']))
        self.assertGreaterEqual(ja, 0.7)
        self.assertLess(jb, 0.3)

    def test_finish_rows(self):
        f = {'repo': 'r', 'commit': '0' * 40, 'path': 'a.js', 'blob': '1' * 40}
        rows = X.finish_rows(X.js_rows(JS), f)
        self.assertTrue(rows)
        for r in rows:
            self.assertEqual(len(r['unit_id']), 16)
            self.assertEqual(r['pure'], not r['side_effects'])
            self.assertGreaterEqual(r['n_lines'], 3)
            self.assertGreaterEqual(r['n_tokens'], 12)
        t = X.to_table(rows)
        self.assertEqual(t.schema, X.ARROW_SCHEMA)


class Terms(unittest.TestCase):
    def test_terms(self):
        self.assertEqual(X.unit_terms(['cableLengthM', 'totalKWh', 'a', 'm'], ['11 kV feeder', 'name']),
                         ['cable', 'feeder', 'kv', 'kwh', 'm'])

    def test_single_letters_need_context(self):
        # Non-first pieces without a number or unit context no longer count (v2 gap a).
        self.assertEqual(X.unit_terms(['dataA', 'itemM', 'getV', 'rowS'], []), [])
        self.assertEqual(X.unit_terms(['voltageV'], []), ['v', 'voltage'])
        self.assertEqual(X.unit_terms(['span50M'], []), ['m'])
        # Whole parameter names count only when the unit already carries a domain term.
        self.assertEqual(X.unit_terms(['add', 'a', 'b'], [], params=['a', 'b']), [])
        self.assertEqual(X.unit_terms(['dropKv', 'v'], [], params=['v']), ['kv', 'v'])
        # Strings keep the number rule.
        self.assertEqual(X.unit_terms([], ['a b m', '5 m']), ['m'])


if __name__ == '__main__':
    unittest.main()
