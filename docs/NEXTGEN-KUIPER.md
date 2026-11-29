# VEDIC next generation — Kuiper federation, checkpoint 1

Owner mandate 2026-11-29; Neural Link #87 receipt 7262107032.
VEDIC is the map; Kuiper is the ocean. No permanent dictionary mutation,
new identity allocation, source redistribution or public release in this checkpoint.

## Observed baseline
- VEDIC main 1a2433bd5605e0beb36bc88eb0738d73ee0b2c5c; dictionary blob
  e200b665347210ca9ecde63829c98dbd29f1236e: 102 entries, 101 direct sources
  across nine repositories, one composition ORIENT (1 and 5).
- Kuiper main e78ef9441bef8a8c4a3be47095564d24e14770a3: 99,176,646,903 issued
  historical occurrences, 118,219,605,903 address space, 17,359 rows and 102 repos.
- Exact repo basename (case-insensitive) + 12-character commit prefix join:
  94 of 101 direct entries match one row, 7 do not (96–102, GridAtlas commit
  2cc9238caaeeac87de71187e9eae3c7823277d38). This is membership, not line proof.
  No direct entry has a populated family_id in the inspected dictionary/translation join.
- Kuiper tools/key.py resolves addresses; tools/edition_keys.py accepts bodies with
  repo, commit, path, blob, line and id and emits verification receipts. Its clone
  requirement and short-SHA fallback are reasons to refuse unsupported joins.
  wafer_topup.py appends only; old late-arriving commits may never be issued.
  Do not rerun wafer_keys.py to force a missing entry into the address space.
- Existing dictionary_shards.py emits 100-entry detail pages but a whole-catalogue
  search index; docs/LEXICAL-DATA-PLANE.md already specifies derived DuckDB/Parquet
  and existing instrument contracts. data-gridatlas README demonstrates deterministic
  ZSTD Parquet and immutable manifest-first release; data-grid-gb README demonstrates
  retained unresolved locations and small browser products.
- Open PRs 37/38 own CVAA source-link/registry changes; TACIT 20–23 own existing
  evidence/composition work. Do not replace them.

## Candidate adapter
Run from a VEDIC checkout with disposable output paths:
    python tools/kuiper_federation.py --requests /tmp/vedic-bodies.json
From a separately pinned Kuiper checkout with complete authorised local Git clones:
    python tools/edition_keys.py --bodies /tmp/vedic-bodies.json --roots /path/to/clones --out /tmp/vedic-keys.json
Retain exact producer revision, wafer and repo-table hashes, receipt bytes and logs.
Then, from VEDIC:
    python tools/kuiper_federation.py --receipts /tmp/vedic-keys.json --kuiper-commit e78ef9441bef8a8c4a3be47095564d24e14770a3 --output /tmp/vedic-projection.json

Adapter checks both endpoint receipts, full Git pins, exact repository and blob,
producer flags, arithmetic and interval continuity. No new address calculation
except consistency checks. The receipt is not independently authenticated;
a trusted, replayed producer invocation is a prerequisite for admission.
Absent evidence stays unresolved. ORIENT resolves via its existing components.
Reverse key/source lookup is an intentionally linear pilot, not a million-row index.
Outputs are disposable, not Pages assets; CLI refuses to overwrite output paths.
No claim of runtime package compatibility, full Spider dependency closure, or
end-to-end source proof. Existing source validation remains authoritative.

## Next acceptance gates
1. Replay pinned producer against actual Git clones, independently resolve both
   endpoints using Kuiper key.py and reject short-prefix ambiguity. Verify original
   source spans with VEDIC source_evidence.py. Retain immutable receipts, not source.
2. Read and pin actual Modular Star, Spider Genome, Maths Genome, CVAA, Chemistry,
   SEED, Teleprinter and Neural Link producer contracts before adding their
   joins. Existing VEDIC lexical documentation is guidance, not proof of interfaces.
3. Derive manifest-addressed 100-command shards and bounded keyword postings,
   with Parquet/DuckDB for local queries. Benchmark synthetic 10k, 100k, 1m separately;
   report bytes, cold/warm p50/p95, peak memory, correctness and update costs.
   No synthetic admission, no whole-catalogue browser download at scale.
4. Use ORIENT as baseline and compare a new engineering composition against
   existing TACIT receipts, measuring source lines reused/new, dependency closure,
   duplicate candidates and same acceptance tests against conventional generation.
5. Integrate Kuiper links in existing details only; coordinate CVAA fixes,
   run all existing CI including browser smoke and verify served bytes after
   release. Retain permanent numbers, SCADA UI, alphabetic order and rollback.

Checkpoint 1 is additive candidate code and unit fixtures only. No merge until
the relevant current-head validations and independent integration gates pass.
