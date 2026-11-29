"""Replay the original Kuiper forward and reverse instruments on the explicit pinned historical source groups.

Requires complete trees for pinned commits in local authorised Git checkouts.
No source text or producer receipt is published; only a compact evidence receipt.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from kuiper_federation import plan, project, reverse_key, reverse_source, require
from semantic_compiler import strict_json

ROOT = Path(__file__).resolve().parents[1]
KUIPER = "e78ef9441bef8a8c4a3be47095564d24e14770a3"
SOURCE_REPO = "ventus-grid-engine"
SOURCE_COMMIT = "487ec7bd38dfa5aecb1c75da53b4a866ab2101cb"
# Catalogue repository, exact wafer spelling, expected command count.
GROUPS = {
    SOURCE_COMMIT: (SOURCE_REPO, SOURCE_REPO, 21),
    "7c2a7b42905674fdcd3aa4bb50af14bc352a7747": (SOURCE_REPO, SOURCE_REPO, 31),
    "e8b04bea0d369e422cd6313981f1d51cbc4347b9": ("kuiper-belt", "Kuiper-belt", 18),
}
CONTROL_IDS = {"GG2050-VEDIC-000001", "GG2050-VEDIC-000005"}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], timeout=120)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def replay(kuiper, roots, source_commit=SOURCE_COMMIT):
    require(source_commit in GROUPS, "unreviewed source group")
    source_repo, wafer_repo, expected_count = GROUPS[source_commit]
    require(git(kuiper, "rev-parse", "HEAD").decode().strip() == KUIPER, "Kuiper checkout revision")
    files = ("tools/edition_keys.py", "tools/key.py", "cosmos/wafer.tsv", "cosmos/repos.tsv")
    if (kuiper / "data/blob-lines-history.tsv").exists():
        files += ("data/blob-lines-history.tsv",)
    pins = {}
    for name in files:
        raw = (kuiper / name).read_bytes()
        require(raw == git(kuiper, "show", f"{KUIPER}:{name}"), "Kuiper checkout bytes differ")
        pins[name] = digest(raw)
    d_raw, t_raw = [(ROOT / name).read_bytes() for name in ("data/dictionary.json", "data/translation-geodesy.json")]
    d, t = strict_json(d_raw), strict_json(t_raw)
    _, all_requests = plan(d, t)
    requests = [r for r in all_requests if r["repo"] == source_repo and r["commit"] == source_commit]
    ids = {r["id"].split(":")[0] for r in requests}
    require(len(ids) == expected_count and len(requests) == 2 * len(ids), "incomplete source group")
    if source_commit == SOURCE_COMMIT:
        require(CONTROL_IDS <= ids, "missing original controls")
    require(git(roots / wafer_repo, "rev-parse", "HEAD").decode().strip() == source_commit,
            "source checkout revision")
    spec = importlib.util.spec_from_file_location("pinned_kuiper_key", kuiper / "tools/key.py")
    key = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(key)
    key.ROOTS = str(roots)
    key.load_cache()
    commits, space, issued = key.load()
    source_bytes = {}
    for r in requests:
        matches = [c for c in commits if c["sha"] == r["commit"][:12]]
        require(len(matches) == 1 and matches[0]["name"] == wafer_repo, "ambiguous or missing wafer commit")
        repo = roots / wafer_repo
        require(git(repo, "rev-parse", r["commit"][:12]).decode().strip() == r["commit"], "short Git SHA mismatch")
        require(git(repo, "rev-parse", f'{r["commit"]}:{r["path"]}').decode().strip() == r["blob"], "wrong source blob")
        body = git(repo, "cat-file", "blob", r["blob"])
        require(b"\x00" not in body[:8000], "binary source blob")
        line_count = body.count(b"\n") + int(bool(body) and not body.endswith(b"\n"))
        require(1 <= r["line"] <= line_count, "source line outside blob")
        source_bytes[r["id"]] = body
    with tempfile.TemporaryDirectory() as tmp:
        req, out = Path(tmp)/"requests.json", Path(tmp)/"receipts.json"
        req.write_text(json.dumps(requests), encoding="utf-8")
        proc = subprocess.run([sys.executable, str(kuiper/"tools/edition_keys.py"), "--bodies", str(req),
                               "--roots", str(roots), "--out", str(out)], capture_output=True, timeout=600)
        require(proc.returncode == 0, "Kuiper producer refused")
        raw = out.read_bytes()
        producer = strict_json(raw)
    rows = project(d, t, producer, KUIPER)
    checks = []
    for request in requests:
        identity, _ = request["id"].split(":")
        row = next(r for r in rows if r["id"] == identity)
        require(row["kuiper"]["state"] == "PRODUCER_VERIFIED", "projection refused")
        receipt = next(r for r in producer["bodies"] if r["id"] == request["id"])
        address = receipt["key"]
        msg, status = key.resolve(commits, space, address)
        line = source_bytes[request["id"]].split(b"\n")[request["line"]-1].decode("utf-8", "replace").rstrip("\r")
        expected = f'  {request["path"]} : {request["line"]}   (blob {request["blob"][:12]})\n  | {line[:200]}'
        require(status == 0 and msg.endswith(expected), "independent reverse resolution mismatch")
        require(identity in reverse_key(rows, address), "reverse VEDIC key mismatch")
        require(identity in reverse_source(rows, "Ventusltd/"+request["repo"], request["commit"],
                                          request["blob"], request["path"], request["line"]), "reverse source mismatch")
        checks.append({**request, "key": address, "blob_sha256": digest(source_bytes[request["id"]]),
                       "independent_reverse": True})
    # Compare exact sets at every verified interval boundary and adjacent key.
    # Overlaps must return every command, not just the first match.
    intervals = {r["id"]: r["kuiper"]["interval"] for r in rows if r["id"] in ids}
    probes = {k + delta for lo, hi in intervals.values() for k in (lo, hi) for delta in (-1, 0, 1)}
    for address in sorted(probes):
        expected = {identity for identity, (lo, hi) in intervals.items() if lo <= address <= hi}
        require(set(reverse_key(rows, address)) == expected, "reverse interval membership disagreement")
    return {"schema":"vedic.kuiper.replay.v1", "producer_commit": KUIPER,
            "producer_files_sha256": pins, "dictionary_sha256":digest(d_raw),
            "translations_sha256":digest(t_raw), "raw_receipt_sha256":digest(raw),
            "address_space":space, "issued":issued, "endpoints":checks,
            "source_group":{"repo":source_repo,"commit":source_commit,"commands":len(ids),
                            "endpoints":len(checks),"boundary_probes":len(probes),
                            "direct_catalogue_commands":len(all_requests)//2},
            "scope":"explicit pinned historical source group; no runtime admission or public promotion"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kuiper", type=Path, required=True)
    p.add_argument("--roots", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--source-commit", choices=GROUPS, default=SOURCE_COMMIT)
    a = p.parse_args()
    result = replay(a.kuiper.resolve(), a.roots.resolve(), a.source_commit)
    with a.out.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
