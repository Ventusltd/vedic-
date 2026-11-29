"""Replay the original Kuiper forward and reverse instruments on MEASURE/BEARING.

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
IDS = {"GG2050-VEDIC-000001", "GG2050-VEDIC-000005"}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], timeout=120)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def replay(kuiper, roots):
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
    requests = [r for r in all_requests if r["id"].split(":")[0] in IDS]
    require(len(requests) == 4, "expected four endpoints")
    spec = importlib.util.spec_from_file_location("pinned_kuiper_key", kuiper / "tools/key.py")
    key = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(key)
    key.ROOTS = str(roots)
    key.load_cache()
    commits, space, issued = key.load()
    source_bytes = {}
    for r in requests:
        matches = [c for c in commits if c["sha"] == r["commit"][:12]]
        require(len(matches) == 1 and matches[0]["name"] == r["repo"], "ambiguous or missing wafer commit")
        repo = roots / r["repo"]
        require(git(repo, "rev-parse", r["commit"][:12]).decode().strip() == r["commit"], "short Git SHA mismatch")
        require(git(repo, "rev-parse", f'{r["commit"]}:{r["path"]}').decode().strip() == r["blob"], "wrong source blob")
        source_bytes[r["id"]] = git(repo, "cat-file", "blob", r["blob"])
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
    return {"schema":"vedic.kuiper.replay.v1", "producer_commit": KUIPER,
            "producer_files_sha256": pins, "dictionary_sha256":digest(d_raw),
            "translations_sha256":digest(t_raw), "raw_receipt_sha256":digest(raw),
            "address_space":space, "issued":issued, "endpoints":checks,
            "scope":"four endpoints; no runtime admission or public promotion"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kuiper", type=Path, required=True)
    p.add_argument("--roots", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    result = replay(a.kuiper.resolve(), a.roots.resolve())
    with a.out.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
