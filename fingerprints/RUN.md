# Fingerprints full run trigger

Committing a change to this file on `main` runs the whole fingerprints pipeline on GitHub
(`.github/workflows/fingerprints.yml`, job `run`): clone every public Ventusltd repository,
download the Modular Star database (release `modular-star` in Ventusltd/stars), then
extract.py -> candidates.py -> modular_join.py -> enrich.py. Results are uploaded as the
workflow artifact `fingerprints-<run number>` (90 days); nothing is committed back.

To trigger a run, change the line below (any edit counts) and commit.

Requested: 2026-12-05 — first run to prove the Modular Star join (expect `ms_families`,
`ms_lines` and `underground_url` filled in out/candidates.parquet and a non-empty
out/modular-join-summary.json). Reason: review of 2026-12-05, fingerprints/reviews/2026-12-05-top20.md.

The proposed dictionary entries in fingerprints/reviews/ are CANDIDATES only. This run does not
change data/dictionary.json; the owner accepts or rejects each word.
