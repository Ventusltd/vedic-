# Fingerprints data contract (v1)

Shared by extract.py (writes) and candidates.py (reads). Change it only by bumping `schema` and
updating both scripts and their tests together.

## out/units.parquet — one row per code unit (function, method or class)

| column | type | meaning |
|---|---|---|
| schema | string | `vedic-fingerprint-units-v1` |
| unit_id | string | sha256 of `repo@commit:path:line_from-line_to`, first 16 hex |
| repo, commit, path, blob | string | where it is: repo name, 40-hex commit, path, 40-hex blob SHA |
| lang | string | `python`, `javascript` (js/mjs/cjs/ts/jsx/tsx and inline `<script>` in html) |
| kind | string | `function`, `method`, `class`, `arrow` |
| name | string | declared name (`<anonymous>` if none) |
| params | list<string> | parameter names |
| line_from, line_to | int32 | 1-based, inclusive, in the blob at that commit |
| n_lines, n_tokens | int32 | size |
| exact_hash | string | sha256 of the unit text with whitespace runs collapsed and comments removed |
| struct_hash | string | sha256 of the token stream with identifiers -> `ID`, numbers -> `NUM`, strings -> `STR`, keywords/operators kept |
| minhash | list<uint32> | 64 values, MinHash of 5-token shingles of the structural stream (seeded, deterministic) |
| doc | string | leading docstring/comment, cleaned, max 300 chars ('' if none) |
| calls | list<string> | names called inside the unit (deduplicated, max 50) |
| unit_terms | list<string> | domain/unit tokens found in names, params and strings (km, m, kv, v, kw, kva, kvar, mw, mwh, kwh, a, amps, ohm, hz, deg, rad, bearing, lat, lon, voltage, current, power, cable, substation, solar, pv, battery, grid, ...) |
| side_effects | list<string> | categories detected: `dom`, `network`, `storage`, `filesystem`, `process`, `console`, `random`, `time` |
| pure | bool | `side_effects` empty |

Units under 3 lines or 12 tokens are skipped. Minified/one-line files are skipped (avg > 400 bytes/line).
Files: same selection as Explore Code (code extensions, no vendor/dist/build/node_modules/*.min.*, <= 1 MB),
each blob once, newest of each timestamp family (paths equal once 20YYMMDD[hhmm] is masked).

## out/candidates.parquet — one row per cluster proposed as a VEDIC candidate

cluster_id, score (float), struct_hash, size (units), repos (list), n_repos, names (list, most common first),
suggested_word (UPPER verb), already_vedic (string word or ''), capability_draft, units_found (list),
pure_share (float), import_hint, members (list of unit_id), rules_version, state (`CANDIDATE`, never accepted automatically).

## rules.json — the improvable part

Thresholds and weights live here, never in code. Each run records `rules_version` and the sha256 of
rules.json, so results are always traceable to the rules that produced them.
