#!/usr/bin/env python3
"""Write out/candidates.html: a static review page of fingerprint candidates (no JavaScript).

Reads out/candidates.parquet (with the optional columns added by modular_join.py and enrich.py),
out/units.parquet for member locations and, when present, out/units-modular.parquet for each member's
Modular Star family and first permanent line. Generated, so it lives in out/ and is never committed.
Colours: the GlobalGrid2050 / Pipeline News palette.

Usage: python fingerprints/review_page.py --out fingerprints/out [--rules fingerprints/rules.json]
"""
import argparse
import html
import json
from pathlib import Path

import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
UNDERGROUND = ("https://globalgrid2050.com/testcode/wafer-development-environment/"
               "202609180205-underground/?line=%d")
MEMBERS_SHOWN = 3
MEMBERS_MAX = 40

CSS = """
:root{--bg:#000;--panel:#0b0e14;--line:#2f343d;--text:#fff;--muted:#a6adbb;--link:#66ccff;--accent:#00ffff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
main{max-width:1200px;margin:0 auto;padding:20px}
h1{color:var(--accent);font-size:20px;margin:0 0 6px;letter-spacing:.04em}
h2{font-size:16px;margin:0;color:var(--text)}
a{color:var(--link)}
.muted{color:var(--muted)}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:4px;padding:12px 14px;margin:12px 0}
.note{border-left:3px solid var(--accent)}
.cand header{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:baseline}
.rank{color:var(--muted)}
.word{color:var(--accent);font-weight:bold}
.score{margin-left:auto;color:var(--accent)}
.tag{border:1px solid var(--line);border-radius:3px;padding:0 5px;color:var(--muted);font-size:12px}
.tag.vedic{color:var(--accent);border-color:var(--accent)}
dl{display:grid;grid-template-columns:max-content 1fr;gap:3px 12px;margin:8px 0 0}
dt{color:var(--muted)}
dd{margin:0;overflow-wrap:anywhere}
ul{margin:4px 0;padding-left:18px}
details{margin-top:6px}
summary{color:var(--muted);cursor:pointer}
pre{background:var(--bg);border:1px solid var(--line);padding:8px;overflow:auto;white-space:pre-wrap}
nav a{margin-right:8px}
"""


def esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def github_url(unit, owner):
    repo = unit["repo"] if "/" in unit["repo"] else f"{owner}/{unit['repo']}"
    return (f"https://github.com/{repo}/blob/{unit['commit']}/{unit['path']}"
            f"#L{unit['line_from']}-L{unit['line_to']}")


def proposed_entry(row, units, owner):
    """A draft dictionary entry for a reviewer to copy; no number or gg_id is invented here."""
    hint_repo, _, rest = (row.get("import_hint") or "").partition("/")
    name = rest.rsplit("::", 1)[-1] if "::" in rest else (row["names"][0] if row["names"] else "")
    first = next((units[m] for m in row["members"] if m in units and units[m]["name"] == name), None)
    first = first or next((units[m] for m in row["members"] if m in units), None)
    repo = hint_repo if "/" in hint_repo else f"{owner}/{hint_repo}"
    entry = {
        "number": "ASSIGNED AT REVIEW (next_number)",
        "word": row.get("suggested_word") or "",
        "kind": "FUNCTION",
        "translation_ref": f"fingerprint:{repo}:{name}",
        "inputs": list(first["params"] or []) if first else [],
        "output": None,
        "purpose": row.get("capability_draft") or "",
        "state": "CANDIDATE",
        "periodic_category": row.get("periodic_category_proposed") or None,
        "periodic_block_candidate": row.get("periodic_block_proposed") or "Unresolved",
        "source": github_url(first, owner) if first else None,
        "fingerprint_cluster": row["cluster_id"],
        "family_id": row.get("ms_family_main"),
    }
    return json.dumps(entry, indent=1, ensure_ascii=False)


def member_item(unit, owner, ms):
    label = f"{unit['repo']}:{unit['path']}#L{unit['line_from']}-L{unit['line_to']} {unit['name']}"
    extra = ""
    info = ms.get(unit["unit_id"]) or {}
    if info.get("ms_family") is not None:
        extra += f" <span class='tag'>family {esc(info['ms_family'])}</span>"
    if info.get("ms_line") is not None:
        extra += (f" <a class='tag' href='{esc(UNDERGROUND % info['ms_line'])}'>line {esc(info['ms_line'])}</a>")
    return f"<li><a href='{esc(github_url(unit, owner))}'>{esc(label)}</a>{extra}</li>"


def render(rows, units, ms, owner, summary=None, limit=None):
    shown = rows[:limit] if limit else rows
    rules_version = rows[0]["rules_version"] if rows else ""
    out = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        "<title>VEDIC fingerprint candidates</title>",
        f"<style>{CSS}</style></head><body><main>",
        "<h1>VEDIC FINGERPRINT CANDIDATES</h1>",
        f"<p class='muted'>{len(rows)} candidates, rules <code>{esc(rules_version)}</code>, "
        f"generated by <code>fingerprints/review_page.py</code> (deterministic: same inputs, same page). "
        f"Every row is <b>CANDIDATE</b>; nothing here is accepted automatically.</p>",
        "<section class='panel note'><h2>How to accept a candidate</h2><ol>",
        "<li>Open the member links and read the source: same structure is not the same meaning, "
        "and a shared name is a lead, not proof.</li>",
        "<li>If it is a real reusable capability, copy the proposed entry below it into "
        "<code>data/dictionary.json</code> through the normal review process (a pull request "
        "reviewed by a human or AI reviewer). Assign the number from <code>next_number</code> "
        "there; never renumber existing entries or invent Modular Star IDs.</li>",
        "<li>Replace the drafted fields with evidence: output with units, purpose, limits, "
        "and the Modular Star family, element and line IDs once resolved.</li>",
        "<li>Fields marked <i>proposed</i> (Elements keys, periodic category and block) are "
        "suggestions from likeness, not classifications.</li></ol></section>",
    ]
    if summary:
        out.append(f"<p class='muted'>Pipeline: {esc(summary)}</p>")
    for rank, r in enumerate(shown, 1):
        members = [units[m] for m in r["members"] if m in units]
        vedic = (f"<span class='tag vedic'>already VEDIC: {esc(r['already_vedic'])}</span>"
                 if r.get("already_vedic") else "")
        sib = r.get("sibling_clusters") or []
        sib_html = (" <span class='tag'>siblings: " + ", ".join(
            f"<a href='#c-{esc(c)}'>{esc(c)}</a>" for c in sib) + "</span>") if sib else ""
        out.append(f"<article class='panel cand' id='c-{esc(r['cluster_id'])}'><header>"
                   f"<span class='rank'>#{rank}</span><span class='word'>{esc(r['suggested_word'] or '-')}</span>"
                   f"<h2>{esc(', '.join(r['names'][:4]))}</h2>{vedic}{sib_html}"
                   f"<span class='score'>score {r['score']:.1f}</span></header><dl>")

        def field(label, value):
            out.append(f"<dt>{esc(label)}</dt><dd>{value}</dd>")

        field("capability", esc(r.get("capability_draft")))
        field("size", f"{r['size']} units in {r['n_repos']} repos, pure share {r['pure_share']:.2f}")
        field("repos", esc(", ".join(r["repos"])))
        if r.get("units_found"):
            field("units found", esc(", ".join(r["units_found"][:8])))
        field("import hint", esc(r.get("import_hint")))
        fams = r.get("ms_families") or []
        if fams:
            field("Modular Star families", esc(", ".join(str(f) for f in fams[:8])))
        lines = r.get("ms_lines") or []
        if lines:
            field("Modular Star lines", esc(", ".join(str(n) for n in lines)))
        if r.get("underground_url"):
            field("underground", f"<a href='{esc(r['underground_url'])}'>open top member in the wafer "
                                 f"underground reader</a>")
        keys = r.get("elements_keys") or []
        if keys:
            ev = r.get("elements_evidence") or [""] * len(keys)
            field("Elements keys (proposed)", esc(", ".join(f"{k} ({e})" for k, e in zip(keys, ev))))
        if r.get("periodic_category_proposed") or r.get("periodic_block_proposed"):
            field("periodic (proposed)", esc(f"{r.get('periodic_category_proposed') or '?'} / "
                                             f"{r.get('periodic_block_proposed') or 'Unresolved'}")
                  + f" <span class='muted'>{esc(r.get('periodic_basis'))}</span>")
        field("cluster", f"<code>{esc(r['cluster_id'])}</code>")
        out.append("</dl><ul>")
        out += [member_item(u, owner, ms) for u in members[:MEMBERS_SHOWN]]
        out.append("</ul>")
        if len(members) > MEMBERS_SHOWN:
            out.append(f"<details><summary>{len(members) - MEMBERS_SHOWN} more members</summary><ul>")
            out += [member_item(u, owner, ms) for u in members[MEMBERS_SHOWN:MEMBERS_MAX]]
            if len(members) > MEMBERS_MAX:
                out.append(f"<li class='muted'>and {len(members) - MEMBERS_MAX} more in candidates.parquet</li>")
            out.append("</ul></details>")
        out.append("<details><summary>proposed dictionary entry (copy after review)</summary>"
                   f"<pre>{esc(proposed_entry(r, units, owner))}</pre></details></article>")
    if limit and len(rows) > limit:
        out.append(f"<p class='muted'>{len(rows) - limit} lower-ranked candidates are in "
                   f"candidates.parquet.</p>")
    out.append("</main></body></html>")
    return "\n".join(out) + "\n"


def write(out_dir, rules_path=None, limit=None):
    out = Path(out_dir)
    rows = pq.read_table(out / "candidates.parquet").to_pylist()
    cols = ["unit_id", "repo", "commit", "path", "name", "params", "line_from", "line_to"]
    units = {u["unit_id"]: u for u in pq.read_table(out / "units.parquet", columns=cols).to_pylist()}
    ms = {}
    if (out / "units-modular.parquet").is_file():
        ms = {u["unit_id"]: u for u in pq.read_table(out / "units-modular.parquet").to_pylist()}
    rules_path = Path(rules_path) if rules_path else HERE / "rules.json"
    owner = "Ventusltd"
    if rules_path.is_file():
        owner = json.loads(rules_path.read_text(encoding="utf-8")).get("github_owner", owner)
    parts = []
    for name in ("clusters-summary.json", "modular-join-summary.json", "enrich-summary.json"):
        p = out / name
        if p.is_file():
            s = json.loads(p.read_text(encoding="utf-8"))
            if name.startswith("clusters"):
                parts.append(f"{s.get('units_total')} units, {s.get('clusters')} clusters "
                             f"({s.get('clusters_split', 0)} split)")
            elif name.startswith("modular"):
                parts.append(s.get("note") or f"Modular Star joined {s.get('joined')} units")
            else:
                parts.append(f"{s.get('candidates_with_elements')} with Elements keys, "
                             f"{s.get('candidates_with_category')} with a proposed category")
    path = out / "candidates.html"
    path.write_text(render(rows, units, ms, owner, "; ".join(parts), limit), encoding="utf-8")
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=HERE / "out")
    ap.add_argument("--rules", type=Path, default=HERE / "rules.json")
    ap.add_argument("--limit", type=int, default=0, help="only the top N candidates (0 = all)")
    a = ap.parse_args()
    print(write(a.out, a.rules, a.limit or None))


if __name__ == "__main__":
    main()
