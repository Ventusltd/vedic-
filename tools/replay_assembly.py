"""AI-selected command composition experiment, not an admitted application."""
import argparse
import hashlib
import json
import math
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
ENGINE_COMMIT = "7c2a7b42905674fdcd3aa4bb50af14bc352a7747"
ENGINE_PATH = "engine/current-from-power.js"
ENGINE_BLOB = "78dc747eff3c8e5d8b756fac1652674dc7c3c320"
ENGINE_ID = "GG2050-VEDIC-000069"
QUERIES = {"convert apparent power to current":ENGINE_ID,"measure":"GG2050-VEDIC-000001","bearing":"GG2050-VEDIC-000005",
           "follow waypoints":"GG2050-VEDIC-000097","detect destination arrival":"GG2050-VEDIC-000102"}


def run(repo, engine=None):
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
    composition = None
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
        if engine is not None:
            s = source_by_id[ENGINE_ID]
            require((s["repo"],s["commit"],s["path"],s["blob"]) == ("Ventusltd/ventus-grid-engine",ENGINE_COMMIT,ENGINE_PATH,ENGINE_BLOB), "engineering source drift")
            raw = pinned_git_file(engine,ENGINE_COMMIT,ENGINE_PATH)
            require(hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==ENGINE_BLOB,"engineering blob mismatch")
            (stage/"current-from-power.mjs").write_bytes(raw)
            product = (ROOT/"tools/circuit_visit.mjs").read_bytes()
            (stage/"circuit_visit.mjs").write_bytes(product)
            composition = compare_circuit(stage)
            composition.update({"new_product_lines":len(product.splitlines()),"additional_production_lines":len(raw.splitlines()),"source":s,"source_sha256":hashlib.sha256(raw).hexdigest(),"tacit_admission":"NOT_ADMITTED"})
    return {"schema":"vedic.ai-assembly-experiment.v1","source_commit":COMMIT,
            "dictionary_sha256":hashlib.sha256(d_raw).hexdigest(),
            "translations_sha256":hashlib.sha256(t_raw).hexdigest(),"discovery":discovered,
            "source_files":measured,"reused_production_lines":sum(measured[p]["lines"] for p in PRODUCTION),
            "new_product_implementation_lines":composition["new_product_lines"] if composition else 0,"new_composition":composition,"experiment_fixture_lines":len((ROOT/"tools/assembly_fixture.mjs").read_bytes().splitlines()),
            "original_tests_passed":int(total.group(1)), "comparison":result,
            "scope":"Experimental reuse of existing SatNav composition; direct one-target comparison only; vendor maths not asserted identical to Grid Engine functions; no new package admission or routing/access claim."}


def compare_circuit(stage):
    # Independent Python arithmetic and explicit location-state cases.
    cases, expected = [], []
    for power,voltage,phase in ((1e6,33000,"three"),(5e6,132000,"three"),(10000,230,"single")):
        for lon,acc,stamp,status in ((0,3,20000,"complete"),(.001,3,20000,"guiding"),(0,31,20000,"waiting"),(0,3,0,"waiting"),(0,20,20000,"guiding")):
            cases.append({"target":[0,0],"fix":{"longitude":lon,"latitude":0,"accuracyM":acc,"timestampMs":stamp},
                          "nowMs":20000,"apparentPowerVa":power,"voltageV":voltage,"phases":phase})
            expected.append((power/(voltage*(math.sqrt(3) if phase=="three" else 1)),status))
    for changes in ({"voltageV":0},{"apparentPowerVa":-1},{"phases":"invalid"},{"target":[181,0]},{"voltageV":"33000"}):
        cases.append({**cases[0],**changes})
        expected.append(None)
    result = strict_json(subprocess.run(["node",str(stage/"circuit_visit.mjs")],input=json.dumps(cases).encode(),
                                      capture_output=True,check=True,timeout=30).stdout)
    require(len(result)==len(expected),"composition count mismatch")
    for actual,want in zip(result,expected):
        if want is None:
            require(actual["ok"] is False,"invalid input accepted")
        else:
            require(actual["ok"] is True,"valid input refused")
            r=actual["result"]
            require(math.isclose(r["planned"]["currentA"],want[0],rel_tol=1e-12) and
                    r["measuredPosition"]["status"]==want[1] and r["approval"]=="NOT_ASSESSED",
                    "cross-domain comparison disagreement")
    return {"cases":len(cases),"matched":len(expected),"valid_cases":15,"refusals":5,
            "scope":"Fresh single-target circuit visit; independent Python arithmetic and explicit state expectations, not real GPS or design approval."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gridatlas",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--engine",type=Path)
    a=p.parse_args()
    result=run(a.gridatlas,a.engine)
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(result,f,indent=2)
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
