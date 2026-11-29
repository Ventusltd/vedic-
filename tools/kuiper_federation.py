"""Read-only VEDIC adapter for the existing Kuiper edition_keys.py producer.

No address allocation, source mirroring, admission or publication. Producer
receipts are assertions from a separately pinned/replayed Kuiper run, not
independent verification by this consumer.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

OID = re.compile(r"[0-9a-f]{40}")
SOURCE_FIELDS = ("repo", "commit", "blob", "path", "first", "last")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def source_pin(s):
    s = {k: s[k] for k in SOURCE_FIELDS}
    require(bool(re.fullmatch(r"Ventusltd/[A-Za-z0-9_.-]+", s["repo"])), "invalid repository")
    require(all(isinstance(s[k], str) and OID.fullmatch(s[k]) for k in ("commit", "blob")), "invalid Git pin")
    require(isinstance(s["path"], str) and all(p not in ("", ".", "..") for p in s["path"].split("/")), "invalid path")
    require(type(s["first"]) is int and type(s["last"]) is int and 1 <= s["first"] <= s["last"], "invalid span")
    return s


def plan(dictionary, translations):
    records = {r["id"]: r for r in translations["records"]}
    require(len(records) == len(translations["records"]), "duplicate translation")
    entries = dictionary["entries"]
    ids = {e["gg_id"] for e in entries}
    require(len(ids) == len(entries), "duplicate command")
    result, bodies = [], []
    for e in entries:
        cid = e["gg_id"]
        require(type(e["number"]) is int and e["number"] > 0 and cid == f'GG2050-VEDIC-{e["number"]:06d}', "invalid identity")
        tr = records.get(e.get("translation_ref"), {})
        direct, translated = e.get("source"), tr.get("source")
        if direct and translated:
            require(source_pin(direct) == source_pin(translated), "conflicting source pins")
        source = source_pin(direct or translated) if direct or translated else None
        components = e.get("components", [])
        require(len(components) == len(set(components)) and all(c in ids and int(c.rsplit("-", 1)[1]) < e["number"] for c in components), "invalid dependencies")
        row = {"id": cid, "number": e["number"], "word": e["word"],
               "source": source, "components": components,
               "application": e.get("application"), "estate_group": e.get("estate_group"),
               "modular_identity": {k: e.get(k) if e.get(k) is not None else tr.get(k)
                                    for k in ("family_id", "element_id", "tablet_id", "line_ids")},
               "source_evidence": e.get("receipt"), "source_state": e.get("state"),
               "dependency_state": "VEDIC_COMPONENTS_ONLY" if components else "UNRESOLVED"}
        result.append(row)
        if source:
            for end in ("first", "last"):
                bodies.append({"id": cid + ":" + end, "repo": source["repo"].split("/")[1],
                               "commit": source["commit"], "blob": source["blob"],
                               "path": source["path"], "line": source[end]})
    return result, bodies


def endpoint(request, receipt):
    if not receipt:
        return None, "missing producer receipt"
    if any(receipt.get(k) != request[k] for k in ("id", "repo", "commit", "blob", "path", "line")):
        return None, "receipt request mismatch"
    if receipt.get("wafer_rows_same_sha12"):
        return None, "ambiguous wafer commit prefix"
    if receipt.get("on_wafer") is not True or receipt.get("verified") is not True:
        return None, receipt.get("reason") or "producer did not verify"
    if (not isinstance(receipt.get("repo_on_wafer"), str) or
        receipt["repo_on_wafer"].lower() != request["repo"].lower() or
        receipt.get("blob_at_path") != request["blob"] or
        receipt.get("blob_matches_body") is not True):
        return None, "repository or blob mismatch"
    fields = ("key", "k0", "lines_before", "blob_lines", "commit_lines_measured",
              "commit_lines_wafer", "wafer_row")
    if any(type(receipt.get(k)) is not int or receipt[k] < 0 for k in fields):
        return None, "invalid receipt counts"
    k, k0, before, n, total, wafer_total, _ = (receipt[f] for f in fields)
    if not (total == wafer_total and 1 <= request["line"] <= n and
            before + n <= total and k == k0 + before + request["line"] - 1):
        return None, "inconsistent receipt arithmetic"
    return k, None


def project(dictionary, translations, producer=None, kuiper_commit=None):
    rows, requests = plan(dictionary, translations)
    receipt_map = {}
    if producer is not None:
        require(isinstance(kuiper_commit, str) and bool(OID.fullmatch(kuiper_commit)), "pin Kuiper producer revision")
        expected = {r["id"] for r in requests}
        for r in producer["bodies"]:
            require(r["id"] in expected and r["id"] not in receipt_map, "unknown or duplicate receipt")
            receipt_map[r["id"]] = r
    req = {r["id"]: r for r in requests}
    for row in rows:
        row["kuiper"] = {"state": "UNRESOLVED", "interval": None}
        if not row["source"]:
            row["kuiper"]["reason"] = "composition: navigate its components" if row["components"] else "no source pin"
            continue
        a, b = (row["id"] + ":" + x for x in ("first", "last"))
        ra, rb = receipt_map.get(a), receipt_map.get(b)
        ka, ea = endpoint(req[a], ra)
        kb, eb = endpoint(req[b], rb)
        if ea or eb:
            row["kuiper"]["reason"] = ea or eb
        elif any(ra[k] != rb[k] for k in ("k0", "lines_before", "blob_lines", "wafer_row", "commit_lines_wafer")) or kb - ka != row["source"]["last"] - row["source"]["first"]:
            row["kuiper"]["reason"] = "endpoints do not describe one immutable interval"
        else:
            row["kuiper"] = {"state": "PRODUCER_VERIFIED", "interval": [ka, kb],
                             "producer_commit": kuiper_commit, "wafer_row": ra["wafer_row"]}
    return rows


def reverse_key(rows, key):
    require(type(key) is int and key >= 0, "invalid Kuiper key")
    return sorted(r["id"] for r in rows if r["kuiper"]["state"] == "PRODUCER_VERIFIED"
                  and r["kuiper"]["interval"][0] <= key <= r["kuiper"]["interval"][1])


def reverse_source(rows, repo, commit, blob, path, line):
    require(type(line) is int and line > 0, "invalid source line")
    return sorted(r["id"] for r in rows if r["source"] and
                  tuple(r["source"][k] for k in ("repo", "commit", "blob", "path")) ==
                  (repo, commit, blob, path) and r["source"]["first"] <= line <= r["source"]["last"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dictionary", type=Path, default=Path("data/dictionary.json"))
    p.add_argument("--translations", type=Path, default=Path("data/translation-geodesy.json"))
    p.add_argument("--requests", type=Path)
    p.add_argument("--receipts", type=Path)
    p.add_argument("--kuiper-commit")
    p.add_argument("--output", type=Path)
    a = p.parse_args()
    d, t = (json.loads(x.read_bytes()) for x in (a.dictionary, a.translations))
    if a.requests:
        _, bodies = plan(d, t)
        with a.requests.open("x", encoding="utf-8") as f:
            json.dump(bodies, f, indent=2)
    if a.output:
        raw = a.receipts.read_bytes() if a.receipts else None
        rows = project(d, t, json.loads(raw) if raw else None, a.kuiper_commit)
        envelope = {"schema": "vedic.kuiper-projection.candidate.v1",
                    "dictionary_sha256": hashlib.sha256(a.dictionary.read_bytes()).hexdigest(),
                    "translations_sha256": hashlib.sha256(a.translations.read_bytes()).hexdigest(),
                    "producer_receipts_sha256": hashlib.sha256(raw).hexdigest() if raw else None,
                    "producer_commit": a.kuiper_commit, "rows": rows}
        with a.output.open("x", encoding="utf-8") as f:
            json.dump(envelope, f, indent=2)
    if not a.requests and not a.output:
        p.error("choose --requests or --output")


if __name__ == "__main__":
    main()
