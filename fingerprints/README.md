# Fingerprints: recurring code proposed as VEDIC words

Fingerprints find code that recurs across the estate (the same or nearly the same function in
several repositories) and propose it as a candidate VEDIC word. A function that has been written,
copied or adapted in many places is a good sign of a reusable capability that deserves a plain
English name in `data/dictionary.json`.

Candidates are **never accepted automatically**. Every row carries `state = CANDIDATE` and needs
human or AI review against the source before a dictionary entry is written. Structural likeness
is not semantic equivalence: two functions with the same shape can compute different things, and
missing evidence (no docstring, no unit terms, no callers) stays empty rather than being guessed.
See `docs/VEDIC-LANGUAGE.md` for the statement structure and invariants.

## Pipeline

```
extract.py ──> out/units.parquet ──> candidates.py ──> out/candidates.parquet
 (one row per function,               (cluster, split,     out/candidates.md
  method or class; see                 score, gate,        out/clusters-summary.json
  CONTRACT.md)                         draft)              runs.tsv (+1 line), LATEST.md
                                                               │
                       modular_join.py (optional, Modular Star DB): families, first lines,
                                                               │  underground links
                       enrich.py (optional, Elements catalogue): Elements keys, proposed
                                                               │  periodic category/block
                       review_page.py (called by enrich.py) ──> out/candidates.html
                                                               │
                                     human / AI review  <──────┘
                                           │
                                     data/dictionary.json (only after review)
```

`candidates.py` does the following, with every threshold and weight taken from `rules.json`:

1. Load units; drop those with fewer than `cluster.min_tokens` tokens or with a stop name.
2. Group units with identical `struct_hash` (exact structural duplicates).
3. Merge near-duplicates: one MinHash signature per exact group is split into
   `lsh_bands` bands of `lsh_rows` values; groups sharing a band become candidate pairs, and a pair
   is merged only if its estimated Jaccard (share of equal MinHash values out of 64) is at least
   `near_jaccard`. Merging uses union-find, so clusters are transitive.
3b. Tighten (v2): in each merged cluster of 3+ exact groups, the medoid is the group with the largest
   size-weighted sum of estimated Jaccard to the others. If the other members' average estimated
   Jaccard to the medoid is below `near_jaccard - split_margin`, the medoid keeps only the groups within
   `near_jaccard` of it and the rest are re-joined by their own verified pairs (and tightened again).
   `clusters_split` and `clusters_from_splits` in `clusters-summary.json` count this.
4. `cluster_id` = first 12 hex of sha256 of the sorted member `unit_id`s joined by newlines.
5. Gate on `candidate.min_units`, `min_repos` and `require_pure_share`, then score (0 to 100) and
   drop rows below `min_score`.
6. Fill the candidate fields (CONTRACT.md) from evidence only, sort by score descending then
   `cluster_id`, mark `sibling_clusters`, and write the outputs.

## Running

From the repository root (Python 3.12+, `pyarrow`, `numpy`; no network):

```
python fingerprints/extract.py --src <folder of clones> --out fingerprints/out
python fingerprints/candidates.py --units fingerprints/out/units.parquet \
  --rules fingerprints/rules.json --dictionary data/dictionary.json --out fingerprints/out
python fingerprints/modular_join.py --db /tmp/ms/modular.sqlite --out fingerprints/out   # optional
python fingerprints/enrich.py --out fingerprints/out --dictionary data/dictionary.json \
  --elements <clones>/elements/catalogue/elements.json                                   # optional
python -m unittest discover -s fingerprints -p 'test_*.py'
```

Without `--db`, `modular_join.py` records that nothing was joined; without `--elements`, `enrich.py`
still proposes periodic categories from the dictionary and writes the review page.

Optional: `--ledger PATH` (default `fingerprints/runs.tsv`) and `--latest PATH` (default
`fingerprints/LATEST.md`).

Outputs in `out/`:

- `candidates.parquet`: one row per candidate, schema in CONTRACT.md.
- `candidates.md`: the top 100 as a table, with three example members each linked to GitHub at
  `repo@commit path#Lfrom-Lto`, followed by the per-part scores so a ranking can be explained.
- `clusters-summary.json`: counts at each stage, thresholds, weights, sha256 of `rules.json` and of
  `units.parquet`, runtime and known limits.
- `units-modular.parquet`, `modular-join-summary.json`: from `modular_join.py` (see below).
- `enrich-summary.json`: from `enrich.py`.
- `candidates.html`: static review page (no JavaScript; GlobalGrid2050 / Pipeline News palette):
  every candidate with score, suggested word, names, repos, members linked to GitHub at
  `commit#Lfrom-Lto`, Modular Star family / line / underground link when joined, proposed Elements
  keys and periodic category, and a proposed dictionary entry to copy after review (no number or
  identity is invented: `number` reads "ASSIGNED AT REVIEW").

Each run also appends one line to `runs.tsv` and rewrites `LATEST.md` (top 25, no links).

## rules.json keys

JSON has no comments, so every key is explained here.

| key | meaning |
|---|---|
| `rules_version` | Name of this rule set. Bump it whenever any value below changes; it is written to every candidate row and to `runs.tsv`. |
| `cluster.near_jaccard` | Minimum estimated Jaccard similarity (share of the 64 MinHash values that are equal) for two exact groups to be merged as near-duplicates. |
| `cluster.lsh_bands` | Number of LSH bands the MinHash signature is cut into. |
| `cluster.lsh_rows` | MinHash values per band. `lsh_bands * lsh_rows` must be at most 64. More bands or fewer rows find more candidate pairs (slower, higher recall); every pair is still verified against `near_jaccard`. |
| `cluster.lsh_max_bucket` | If more than this many groups share one band bucket (typically boilerplate), each is compared only with the first in the bucket instead of all pairs. Keeps the run bounded. |
| `cluster.min_tokens` | Units with fewer tokens are ignored (too small to be a capability). |
| `cluster.split_margin` | A merged cluster is split when its members' average estimated Jaccard to the medoid is below `near_jaccard - split_margin` (step 3b). `1.0` switches splitting off. |
| `candidate.min_units` | Minimum cluster size (number of units). |
| `candidate.min_repos` | Minimum number of distinct repositories in the cluster. |
| `candidate.require_pure_share` | Minimum share of members with no detected side effects. |
| `candidate.min_score` | Minimum score (0 to 100) after weighting. `0` keeps every gated cluster. |
| `candidate.max_candidates` | Keep only the top N rows; `0` means no limit. |
| `weights.*` | Relative weight of each score part. The score is `100 * sum(weight * part) / sum(weights)`, each part being in 0..1. A weight of 0 switches a part off. |
| `weights.recurrence` | `log(effective size) / log(scales.recurrence_size_cap)`, capped at 1. Effective size counts at most `scales.recurrence_per_repo_cap` copies per repository, so one file pasted fifty times into one repository does not dominate. |
| `weights.spread` | `(n_repos - 1) / (scales.spread_repos_cap - 1)`, capped at 1. |
| `weights.purity` | Share of members with `pure = true`. |
| `weights.unit_terms` | Distinct `unit_terms` across members (after `unit_terms_ignore`) / `scales.unit_terms_cap`, capped at 1 (domain signal: km, kV, bearing ...). |
| `weights.doc` | 1 if any member has a docstring or leading comment not matching `doc_ignore_regex`. |
| `weights.called_by` | `log1p(callers) / log1p(scales.called_by_cap)`, capped at 1; callers are units outside the cluster whose `calls` contain a member name. |
| `weights.name_consensus` | Share of members carrying the most common name. |
| `weights.size_sanity` | 1 if the median member length is within `ideal_lines_min..ideal_lines_max`; falls linearly below the minimum, and logarithmically above the maximum, reaching 0 at `huge_lines_factor` times the maximum. |
| `weights.verb_known` | 1 if the top name contains a piece found in `verb_lexicon`. |
| `weights.name_specificity` | Distinctive pieces in the top name (alphabetic, 2+ letters, not in `generic_pieces`) / 2, capped at 1. `distanceKm` scores 1, `describe` 0.5. |
| `scales.*` | The caps and ranges used by the parts above. |
| `unit_terms_ignore` | `unit_terms` that are too ambiguous to count (`amp` from `&amp;`, single letters such as `a`, `m`, `v`); removed from scoring and from `units_found`. |
| `doc_ignore_regex` | Case-insensitive regular expressions; a doc that matches is treated as absent for the doc part and the capability draft (generated `Family #...` annotations, provenance stamps, banner lines, bare `@param` tags). |
| `github_owner` | Owner prefixed to repository names without one when building GitHub links. |
| `verb_lexicon` | Maps lower-case name pieces (camelCase, snake_case and kebab-case are split) to an upper-case VEDIC word. Used for `suggested_word` when no dictionary word fits (see below): a hit on the leading piece (after `generic_pieces`) wins if it is a verb; otherwise the first noun hit; otherwise the first hit. |
| `noun_words` | The small part-of-speech list: VEDIC words from `verb_lexicon` that are nouns (VOLTAGE, BEARING, PERCENT, ...). Every other lexicon word counts as a verb. |
| `generic_pieces` | Name pieces skipped by the fallback (get, set, compute, ...). When no piece is in `verb_lexicon`, `suggested_word` is the upper-cased first alphabetic piece of 3+ letters not in this list, else `''`. |
| `stop_names` | Names never worth a word (main, `__init__`, constructor, render, callback, ...); matched case-insensitively and removed before clustering. |
| `stop_name_regex` | Regular expressions; matching names are removed too (test functions, `onClick`-style handlers). |

## Candidate fields drawn from evidence

- `names`: member names, most common first.
- `suggested_word`, in order: (1) the dictionary word whose `translation_ref` name equals a member
  name of two or more word pieces (`dropPercent` -> PERCENT; bare `apply`, `load` are too common);
  (2) the dictionary word whose word pieces all occur in the top name and whose `translation_ref`
  name, inputs and output share at least two (singularised) pieces with it; (3) `verb_lexicon` as
  above; (4) the first non-generic piece of 3+ letters, upper-cased.
- `sibling_clusters`: other candidates with the same top name and the same `already_vedic` word (or
  both none). They stay separate (their structure differs) but should be reviewed together.
- `already_vedic`: the existing dictionary word whose `translation_ref` last segment (after the
  final `:`) equals any member name; lowest dictionary number wins; else `''`. A name match is a
  lead, not proof of identity.
- `capability_draft`: the most frequent first sentence of member docstrings; otherwise a template
  `Computes <name pieces> from <params>` marked as drafted from name and parameters. Nothing else
  is invented.
- `units_found`: member `unit_terms`, most frequent first. `pure_share`: share of pure members.
- `import_hint`: `repo/path::name` of the member whose name is called most by other units (ties
  and no callers fall back to the first member by repo, path and line).

## Modular Star identities

VEDIC reuses Modular Star's permanent numbers and never renumbers them. `modular_join.py` joins every
unit to Modular Star (Ventusltd/stars, release `modular-star`, asset `modular.sqlite.gz`): a unit's
blob is a Modular Star tablet, and its first line is an element's first line, so each unit gets its
permanent element and family number exactly (`exact`), or by at least 80% line overlap (`overlap`),
or not at all (`none`). Each candidate then lists `ms_families` (most common first) and
`ms_family_main`. A candidate holding several families is a near-copy cluster: Modular Star joins
identical logic only, fingerprints also gather copies that drifted.

    gh release download modular-star --repo Ventusltd/stars --pattern modular.sqlite.gz --dir /tmp/ms
    gunzip /tmp/ms/modular.sqlite.gz
    python fingerprints/modular_join.py --db /tmp/ms/modular.sqlite --out fingerprints/out

Line keys (v2): every tablet stores `lines`, the permanent line number of each physical line packed
as unsigned 32-bit little-endian integers, 4 bytes per line (`pack`/`unpack` in
`stars/modular-star/lib.mjs`). A unit's first permanent line is `unpack(lines)[line_from - 1]`, written
as `ms_line` in `units-modular.parquet`. Each candidate gets `ms_lines` (first line of up to 5 members,
in member order) and `underground_url`
(`https://globalgrid2050.com/testcode/wafer-development-environment/202609180205-underground/?line=N`)
for the top member: the `import_hint` member when it has a line, else the first member that has one.
The test builds a synthetic SQLite whose `lines` blobs are packed byte-for-byte as `lib.mjs` packs them.

## Elements catalogue and Periodic Table (proposals)

`enrich.py` (stdlib + pyarrow) adds, as proposals marked `enrichment_state = PROPOSAL`:

- `elements_keys` / `elements_evidence`: Elements catalogue keys (`Ventusltd/elements`,
  `catalogue/elements.json`), strongest first: `family` (the candidate's Modular Star families are in
  the element's `function_keys`: identity), `path+name` (a member lives in one of the element's files
  and carries one of its function names, from `catalogue/functions.json`), `path` (same repo and
  path), `path-family` (same once `20YYMMDD[hhmm]` is masked), `name` (a function name of two or more
  pieces matches). Ties: more members matched, then fewer element files (more specific), then number.
- `periodic_category_proposed`, `periodic_block_proposed`, `periodic_basis`: the `already_vedic`
  entry's category and block; otherwise a vote of the three dictionary entries most similar by name
  pieces (word, `translation_ref` name, inputs, output) to the candidate's names, word and units,
  requiring a shared name piece (unit terms alone are not enough) and Jaccard >= 0.1. The block is
  never `Unresolved`; failing the dictionary it is the symbol of an element matched by `family` or
  `path+name`. Missing evidence stays empty.

The `fingerprints` workflow does not yet call `enrich.py`; add after the join step:
`python fingerprints/enrich.py --out fingerprints/out --dictionary data/dictionary.json --elements clones/elements/catalogue/elements.json`.

The weekly and on-demand `fingerprints` workflow (`.github/workflows/fingerprints.yml`) runs the whole
pipeline on GitHub's machine, including this join, and keeps the tables as a 90-day artifact.

## How to improve

The rules are meant to be changed. The loop is:

1. Read `out/candidates.md`: which rows are boilerplate, which real capabilities are missing or
   ranked too low? The score-parts table shows why each row ranks where it does.
2. Change `rules.json` (thresholds, weights, stop names, verbs) and bump `rules_version`
   (`-v2`, `-v3`, ...).
3. Rerun `candidates.py`. A new line appears in `runs.tsv`.
4. Compare the `runs.tsv` lines (units, clusters, candidates, top candidate) and the new
   `LATEST.md` with the previous ones in git history. Keep the change if the top of the list is
   more clearly reusable domain functions; otherwise revert.

Other improvements:

- **Add verbs**: map new name pieces in `verb_lexicon`, preferring words already in
  `dictionary.json`. Add a case to `test_verb_suggestion` when the mapping matters.
- **Add stop names** for boilerplate that keeps surfacing.
- **Better evidence from extraction**: add `unit_terms` or side-effect patterns in `extract.py`
  together with a test in `test_extract.py`; if the schema changes, bump it in CONTRACT.md and
  update both scripts and tests together.
- **Change the scoring code** only for new kinds of evidence; keep numbers in `rules.json`.

## Tuning history

- v1: first run on the real estate (35,362 units). Top rows were already domain geodesy, but
  generated `Family #...`/provenance annotations counted as docs, `&amp;` counted as the unit
  `amp`, one file copied 51 times into one repository scored full recurrence, and bare common
  names (`at`, `graph`, `describe`) saturated the called-by part.
- v2: `doc_ignore_regex`, `unit_terms_ignore`, `recurrence_per_repo_cap = 3`,
  `called_by_cap = 50`, new `name_specificity` part (weight 5, taken from `name_consensus`),
  more verbs, stop names `at`, `of`, `value`, `build`, `collection`, `graph`.
- v3: banner lines (runs of `-`, `=` or box-drawing characters) also ignored as docs.
- v4: removed `voltage` from `verb_lexicon` so `voltage_drop` suggests `DROP`, not `VOLTAGE`.
- v5 (fingerprints v2): single-letter unit terms (`a`, `m`, `v`, ...) in `extract.py` now count only
  after a number or a unit-context piece (`voltageV`, `span50M`, `cableLengthM`) or as a whole
  parameter name when the unit already has a domain term; before, any non-first piece counted
  (`dataA`, `getV`). `suggested_word` prefers existing dictionary words (8 of 902 words changed:
  `dropPercent` DROP -> PERCENT, `_zoneDrawCirclePoints` PRESENT -> CIRCLE, `_zoneDrawCalcArea`
  PRESENT -> AREA, `buildWhere` WHERE -> QUERY, `nearestProjects` RANK -> FIND NEARBY PROJECTS, ...).
  New `noun_words`, `cluster.split_margin = 0.1` (medoid split) and `sibling_clusters`. On the real
  estate no cluster fell below the split floor (0.7): the loosest of 163 multi-group clusters had an
  average of 0.755 to its medoid, so the 902 candidates and their members are unchanged; the split
  guards against future chaining. The unit-term rule changed `unit_terms` of 3,253 units (about
  3,360 single-letter matches dropped, 560 gained from parameter names); single letters are in
  `unit_terms_ignore`, so scores do not move from it. The top 5 are still the existing words MEASURE,
  DESTINATION, VOLTAGE, BEARING, REPRESENT. (v4 -> v6: 11 of 902 scores changed, all via
  `verb_known` from the new word choice.)
- v6: siblings also for clusters sharing a top name with no dictionary word (118 candidates now list
  siblings; `describe` x3, `createGeoJSONCircle` x2, `lookupOD` x2). Lexicon: `union` -> MERGE
  (`makeUnionFind` was SEARCH from `find`), `near` -> SEARCH (`near(rows, selection)` filters rows
  within a radius), `legality`/`legal` -> CHECK (`legality(kind, cross)` refuses an edge whose ends
  carry different voltages); `legality` therefore gains `verb_known` and rises from #7 to #5.

## Committed versus generated

Committed: `extract.py`, `candidates.py`, `modular_join.py`, `enrich.py`, `review_page.py`, their
tests, `rules.json`, `CONTRACT.md`, this README,
`runs.tsv` (the small ledger showing how each run and rules change moved the results) and
`LATEST.md` (top 25 of the latest run).

Generated, not committed: everything in `out/` (ignored by `fingerprints/.gitignore`).

## Limits

- Clustering is transitive, then tightened around a medoid: members of one cluster need not all be
  near each other, but on average they are near its medoid.
- Equal structure is not equal meaning; equal names are not equal identity.
- Called-by evidence matches bare names, not resolved imports, so common names inflate it.
- Units copied within one repository count towards size but not towards spread.
- Elements path matches show where code lives, not that it is the same logic; a cartridge file holds
  many functions. Only `family` evidence is identity, and it needs the Modular Star database.
- Proposed periodic categories come from name likeness to the 102 existing entries, most of which
  have `periodic_block_candidate = Unresolved`.
