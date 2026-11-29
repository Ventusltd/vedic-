"""Join existing instrument evidence; same-blob witnesses are not exact occurrences."""
import argparse
import hashlib
import json
from pathlib import Path
from semantic_compiler import strict_json
from kuiper_federation import plan, require

ROOT = Path(__file__).resolve().parents[1]


def join(replay):
    inputs = {}
    def read(name):
        raw = (ROOT / "data" / name).read_bytes()
        inputs[name] = hashlib.sha256(raw).hexdigest()
        return strict_json(raw)
    dictionary = read("dictionary.json")
    translations = read("translation-geodesy.json")
    require(replay["dictionary_sha256"] == inputs["dictionary.json"] and
            replay["translations_sha256"] == inputs["translation-geodesy.json"], "stale navigation receipt")
    rows, requests = plan(dictionary, translations)
    expected = {r["id"]: r for r in requests}
    sources = {r["id"]: r["source"] for r in rows}
    binding = read("command-execution-bindings.json")["bindings"]["GG2050-VEDIC-000006"]
    graph = read("nearest-spider.json")
    evidence = read("semantic-compiler-evidence.json")
    result = []
    for op in binding["operations"]:
        identity = op["vedic_id"]
        source = sources[identity]
        require(source == op["source"], "binding source drift")
        ends = []
        for suffix in ("first","last"):
            eid = identity + ":" + suffix
            matches = [r for r in replay["endpoints"] if r["id"] == eid]
            require(len(matches) == 1, "missing or duplicate endpoint")
            r = matches[0]
            require(all(r[k] == value for k,value in expected[eid].items()) and
                    r["independent_reverse"] is True, "navigation request mismatch")
            ends.append(r["key"])
        require(ends[0] == op["kuiper"]["key"] and ends[1]-ends[0] == source["last"]-source["first"],
                "historic Kuiper binding disagreement")
        result.append({"vedic_id":identity,"source":source,"kuiper_interval":ends,
                       "stars_occurrence":op["stars_occurrence"],
                       "spider_static_nodes":[n["id"] for n in graph["nodes"] if n.get("source") == source],
                       "dependencies_from_existing_binding":op["dependencies"]})
    require({r["vedic_id"] for r in result} == set(binding["components"]), "component disagreement")
    return {"schema":"vedic.instrument-evidence-join.v1","inputs_sha256":inputs,
            "kuiper_receipt_sha256":hashlib.sha256(json.dumps(replay,sort_keys=True).encode()).hexdigest(),
            "composition":"GG2050-VEDIC-000006","operations":result,
            "historical_execution":evidence["execution"],"state":"EVIDENCE_JOIN_ONLY",
            "limits":"Replay trust depends on controlled CI; Stars exact occurrence unresolved; Spider static only; no runtime admission."}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("replay",type=Path)
    p.add_argument("out",type=Path)
    a = p.parse_args()
    result = join(strict_json(a.replay.read_bytes()))
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(result,f,indent=2)
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()
