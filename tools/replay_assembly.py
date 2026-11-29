"""AI-selected command composition experiment, not an admitted application."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
from dictionary_shards import build, INDEX, tokens
from semantic_compiler import strict_json, pinned_git_file
from kuiper_federation import require, plan

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "2cc9238caaeeac87de71187e9eae3c7823277d38"
BASE = "tools/satnav/"
VENDOR = BASE + "vendor/9698781539e549deaa6ecaa4a2b34610c1f9fd29/"
PRODUCTION = {
    BASE+"walk/direct.mjs":"cd707422b244857ac4fba1f652d85dd015063652",
    BASE+"guidance/ordered.mjs":"d6d0d0c5a8ac48ffa97a5d2a1d3fa2c50e3616f9",
    BASE+"line/route-follower.mjs":"a0cdb4a6fb808b4b43f87d8bc3a9ac5d20daff8a",
    VENDOR+"nav/compass.mjs":"9813532f1df0ee0a6e99ab6952087d64814586ce",
    VENDOR+"vendor/grid-distance-maths/src/geodesy.mjs":"5a0320ca6db05273fae14f786b20223b088bc60b",
}
TESTS = {
    BASE+"walk/direct.test.mjs":"08be57ba8b869bd01a9d252d58b3af4ee1fb12d3",
    BASE+"guidance/ordered.test.mjs":"ddc8bed462045c1fd3be2536113639b5e135bbb0",
}
QUERIES = {"measure":"GG2050-VEDIC-000001","bearing":"GG2050-VEDIC-000005",
           "follow waypoints":"GG2050-VEDIC-000097","detect destination arrival":"GG2050-VEDIC-000102"}


def run(repo):
    d_raw, t_raw = [(ROOT / name).read_bytes() for name in ("data/dictionary.json","data/translation-geodesy.json")]
    d,t = strict_json(d_raw),strict_json(t_raw)
    index = strict_json(build(d,t)[INDEX])["entries"]
    rows,_ = plan(d,t)
    source_by_id = {r["id"]:r["source"] for r in rows}
    discovered = {}
    for phrase,identity in QUERIES.items():
        terms = set(tokens(phrase).split())
        hits = [r for r in index if terms <= set(r["search"].split())]
        selected = [r for r in hits if tokens(r["word"]) == tokens(phrase)]
        require(len(selected)==1 and selected[0]["gg_id"]==identity,"ambiguous command selection")
        discovered[phrase] = {"candidate_count":len(hits),"selected":identity,"source":source_by_id[identity]}
    for identity in ("GG2050-VEDIC-000097","GG2050-VEDIC-000102"):
        s = source_by_id[identity]
        require(s["commit"]==COMMIT and s["repo"]=="Ventusltd/gridatlas" and PRODUCTION[s["path"]]==s["blob"],"command source drift")
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        measured = {}
        for path,blob in {**PRODUCTION,**TESTS}.items():
            raw = pinned_git_file(repo,COMMIT,path)
            oid = hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
            require(oid==blob,"source blob mismatch")
            target=stage/path
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(raw)
            measured[path]={"blob":oid,"sha256":hashlib.sha256(raw).hexdigest(),"lines":len(raw.splitlines())}
        # Explicit bounded import closure: production modules above; upstream tests use node:test/assert.
        fixture=stage/"assembly_fixture.mjs"
        fixture.write_bytes((ROOT/"tools/assembly_fixture.mjs").read_bytes())
        upstream=subprocess.run(["node","--test",*[str(stage/p) for p in TESTS]],check=True,capture_output=True,text=True,timeout=60)
        require("# fail 0" in upstream.stdout,"upstream tests failed")
        total=re.search(r"(?m)^# tests (\d+)$",upstream.stdout)
        require(total is not None,"test count missing")
        outcome=subprocess.check_output(["node",str(fixture)],timeout=30)
        result=strict_json(outcome)
        require(result["matched_cases"]==result["cases"] and result["cases"]>=8,"baseline mismatch")
    return {"schema":"vedic.ai-assembly-experiment.v1","source_commit":COMMIT,
            "dictionary_sha256":hashlib.sha256(d_raw).hexdigest(),
            "translations_sha256":hashlib.sha256(t_raw).hexdigest(),"discovery":discovered,
            "source_files":measured,"reused_production_lines":sum(measured[p]["lines"] for p in PRODUCTION),
            "new_product_implementation_lines":0,"experiment_fixture_lines":len((ROOT/"tools/assembly_fixture.mjs").read_bytes().splitlines()),
            "original_tests_passed":int(total.group(1)), "comparison":result,
            "scope":"Experimental reuse of existing SatNav composition; direct one-target comparison only; vendor maths not asserted identical to Grid Engine functions; no new package admission or routing/access claim."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gridatlas",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    result=run(a.gridatlas)
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(result,f,indent=2)
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
