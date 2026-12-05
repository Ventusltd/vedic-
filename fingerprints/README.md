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
 (one row per function,               (cluster, score,     out/candidates.md
  method or class; see                 gate, draft)        out/clusters-summary.json
  CONTRACT.md)                                             runs.tsv (+1 line), LATEST.md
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
4. `cluster_id` = first 12 hex of sha256 of the sorted member `unit_id`s joined by newlines.
5. Gate on `candidate.min_units`, `min_repos` and `require_pure_share`, then score (0 to 100) and
   drop rows below `min_score`.
6. Fill the candidate fields (CONTRACT.md) from evidence only, sort by score descending then
   `cluster_id`, and write the outputs.

## Running

From the repository root (Python 3.12+, `pyarrow`, `numpy`; no network):

```
python fingerprints/extract.py ...            # writes fingerprints/out/units.parquet
python fingerprints/candidates.py --units fingerprints/out/units.parquet \
  --rules fingerprints/rules.json --dictionary data/dictionary.json --out fingerprints/out
python -m unittest discover -s fingerprints -p 'test_*.py'
```

Optional: `--ledger PATH` (default `fingerprints/runs.tsv`) and `--latest PATH` (default
`fingerprints/LATEST.md`).

Outputs in `out/`:

- `candidates.parquet`: one row per candidate, schema in CONTRACT.md.
- `candidates.md`: the top 100 as a table, with three example members each linked to GitHub at
  `repo@commit path#Lfrom-Lto`, followed by the per-part scores so a ranking can be explained.
- `clusters-summary.json`: counts at each stage, thresholds, weights, sha256 of `rules.json` and of
  `units.parquet`, runtime and known limits.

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
| `verb_lexicon` | Maps lower-case name pieces (camelCase, snake_case and kebab-case are split) to an upper-case VEDIC verb. The first piece of the top name found here becomes `suggested_word`; words already used in `dictionary.json` are preferred. |
| `generic_pieces` | Name pieces skipped by the fallback (get, set, compute, ...). When no piece is in `verb_lexicon`, `suggested_word` is the upper-cased first alphabetic piece of 3+ letters not in this list, else `''`. |
| `stop_names` | Names never worth a word (main, `__init__`, constructor, render, callback, ...); matched case-insensitively and removed before clustering. |
| `stop_name_regex` | Regular expressions; matching names are removed too (test functions, `onClick`-style handlers). |

## Candidate fields drawn from evidence

- `names`: member names, most common first. `suggested_word`: see `verb_lexicon`.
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

Next: carry each unit's first Modular Star line number (from `tablet.lines`) so a candidate opens in
the wafer's underground reader (`?line=N`, command `block N`), and attach Elements catalogue keys and
the Periodic Table category where they resolve.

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

## Committed versus generated

Committed: `extract.py`, `candidates.py`, their tests, `rules.json`, `CONTRACT.md`, this README,
`runs.tsv` (the small ledger showing how each run and rules change moved the results) and
`LATEST.md` (top 25 of the latest run).

Generated, not committed: everything in `out/` (ignored by `fingerprints/.gitignore`).

## Limits

- Clustering is transitive: members of one cluster need not all be near each other.
- Equal structure is not equal meaning; equal names are not equal identity.
- Called-by evidence matches bare names, not resolved imports, so common names inflate it.
- Units copied within one repository count towards size but not towards spread.
