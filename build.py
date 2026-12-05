#!/usr/bin/env python3
"""Build docs/index.html by inlining data/seed.json into app/template.html.
Copies app/ideas.json (the big generated library) to docs/ if it exists."""
import json, pathlib, shutil, re

ROOT = pathlib.Path(__file__).parent
seed = json.loads((ROOT / "data/seed.json").read_text())

# Same rules the pipeline enforces: fewer than 5 sentences, required fields.
for b in seed:
    for k in ("t", "a", "y", "c", "i"):
        assert b.get(k), f"missing {k} in {b}"
    n = len([s for s in re.split(r"(?<=[.!?])\s+", b["i"].strip()) if s])
    assert n <= 4, f"{b['t']}: {n} sentences"

html = (ROOT / "app/template.html").read_text()
html = html.replace("/*__SEED__*/[]", json.dumps(seed, ensure_ascii=False, separators=(",", ":")))
out = ROOT / "docs"  # GitHub Pages serves this folder
out.mkdir(exist_ok=True)
(out / "index.html").write_text(html)
big = ROOT / "app/ideas.json"
if big.exists():
    shutil.copy(big, out / "ideas.json")
print(f"Built docs/index.html with {len(seed)} seed books" + (" + ideas.json" if big.exists() else ""))
