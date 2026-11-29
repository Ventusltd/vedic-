"""Combine disjoint verified Kuiper groups without allocating addresses."""
import argparse
import hashlib
import json
from pathlib import Path
from kuiper_federation import plan, require
from semantic_compiler import strict_json

ROOT = Path(__file__).resolve().parents[1]
PIN_FIELDS = ("producer_commit", "producer_files_sha256", "dictionary_sha256",
              "translations_sha256", "address_space", "issued")

def validate_intervals(intervals, owners):
    # Within one immutable commit, commands can intentionally overlap.
    # Different commits occupy disjoint regions on the historical wafer.
    ordered = sorted((lo, hi, identity) for identity, (lo, hi) in intervals.items())
    for i, (lo, hi, identity) in enumerate(ordered):
        require(lo <= hi, "reversed interval")
        for other_lo, other_hi, other in ordered[i+1:]:
            if other_lo > hi:
                break
            require(owners[identity] == owners[other], "cross-group interval overlap")


def verify_baseline(coverage, baseline):
    require(baseline["schema"] == coverage["schema"], "wrong baseline schema")
    require(all(coverage[k] == baseline[k] for k in PIN_FIELDS), "baseline pins changed")
    require(len(baseline["intervals"]) == baseline["verified_commands"], "incomplete baseline")
    require(all(coverage["intervals"].get(k) == v for k, v in baseline["intervals"].items()),
            "previous interval changed or missing")


def combine(receipts):
    require(len(receipts) >= 1, "no receipts")
    d, t = [(ROOT / p).read_bytes() for p in
            ("data/dictionary.json", "data/translation-geodesy.json")]
    _, requests = plan(strict_json(d), strict_json(t))
    expected = {r["id"]: r for r in requests}
    pins = {k: receipts[0][k] for k in PIN_FIELDS}
    require(pins["dictionary_sha256"] == hashlib.sha256(d).hexdigest() and
            pins["translations_sha256"] == hashlib.sha256(t).hexdigest(), "stale catalogue")
    groups, ends = [], {}
    for receipt in receipts:
        require(receipt["schema"] == "vedic.kuiper.replay.v1", "wrong schema")
        require(all(receipt[k] == v for k, v in pins.items()), "incompatible replay pins")
        g = receipt["source_group"]
        actual = {r["id"] for r in receipt["endpoints"]}
        intended = {r["id"] for r in requests if (r["repo"], r["commit"]) == (g["repo"], g["commit"])}
        require(actual == intended and len(actual) == len(receipt["endpoints"]) ==
                g["endpoints"] == 2*g["commands"], "incomplete or duplicate group")
        require(g["direct_catalogue_commands"] == len(requests)//2, "wrong denominator")
        for r in receipt["endpoints"]:
            eid = r["id"]
            require(eid not in ends and all(r[k] == v for k,v in expected[eid].items()),
                    "duplicate or mismatched endpoint")
            require(r["independent_reverse"] is True and type(r["key"]) is int and
                    0 <= r["key"] < pins["address_space"], "unverified address")
            ends[eid] = r
        groups.append(g)
    ids = sorted({eid.split(":")[0] for eid in ends})
    intervals, owners = {}, {}
    for identity in ids:
        lo, hi = [ends[identity+":"+suffix] for suffix in ("first","last")]
        require(lo["blob_sha256"] == hi["blob_sha256"] and
                hi["key"] - lo["key"] == hi["line"] - lo["line"], "inconsistent interval")
        intervals[identity] = [lo["key"], hi["key"]]
        owners[identity] = (lo["repo"], lo["commit"])
    validate_intervals(intervals, owners)
    return {"schema":"vedic.kuiper.coverage.v1", **pins, "groups":groups,
            "verified_commands":len(ids), "direct_catalogue_commands":len(requests)//2,
            "verified_endpoints":len(ends), "intervals":intervals,
            "unresolved_commands":sorted({r["id"].split(":")[0] for r in requests}-set(ids)),
            "scope":"Combined controlled replay evidence only; no runtime admission or publication."}

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs", nargs="+", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--baseline", type=Path)
    a = p.parse_args()
    result = combine([strict_json(x.read_bytes()) for x in a.inputs])
    if a.baseline:
        baseline = strict_json(a.baseline.read_bytes())
        verify_baseline(result, baseline)
        result["preserved_baseline_intervals"] = baseline["verified_commands"]
    with a.output.open("x", encoding="utf-8") as f:
        json.dump(result,f,indent=2)
    print(json.dumps(result,indent=2))
