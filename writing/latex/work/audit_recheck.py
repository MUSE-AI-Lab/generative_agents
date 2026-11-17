# -*- coding: utf-8 -*-
"""复审：陈旧 token grep + 新 token 存在性 + 图表预算计数。"""
import re, os
from collections import Counter

TEX = r"D:/CarrieOu/04-Experiments/20260126-GenerativeAgentsCN/generative_agents/writing/latex/nmh-manuscript.tex"
FIGDIR = r"D:/CarrieOu/04-Experiments/20260126-GenerativeAgentsCN/generative_agents/writing/latex"
tex = open(TEX, encoding="utf-8").read()
lines = tex.splitlines()

stale = ["two of four", "2 of 4", "three of eight", "17,280", "16,841", "1,920 sessions",
         "4,320 each", "160 runs", "120 runs", "1,440 sessions", "200 runs (5 personas",
         "100 runs", "40 persona", "40 cells", "160 persona", "160 of the 200",
         "five personas", "four personas", "four batches", "three of the four batches",
         "9.9\\%", "13.1\\%", "0.486", "4.620", "1,661", "2,800", "800 snapshot",
         "2,000 units", "35 reached", "395.47", "pending"]
print("--- STALE TOKENS ---")
for t in stale:
    pat = t.replace("\\%", "%")
    hits = [(i + 1, l.strip()) for i, l in enumerate(lines) if pat in l]
    if hits:
        print("HIT %r:" % t)
        for n, l in hits:
            print("   L%d: %s" % (n, l[:170]))

print("--- NEW TOKENS ---")
for t in ["two of eight", "34,560", "320", "256"]:
    hits = [i + 1 for i, l in enumerate(lines) if t in l]
    print("%r count=%d lines=%s" % (t, len(hits), hits[:12]))

print("--- FIGURES/FILES ---")
figs = re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", tex)
missing = [f for f in figs if not os.path.exists(os.path.join(FIGDIR, f))]
print("includegraphics:", len(figs), "missing:", missing if missing else "none")

envs = Counter(re.findall(r"\\begin\{(figure\*?|table\*?|tableorg)\}", tex))
print("env counts:", dict(envs))
maincaps = re.findall(r"\\caption\{([^}]{0,40})", tex)
edfig = len(set(re.findall(r"Extended Data Fig\.\s*(\d+)", tex)))
edtab = len(set(re.findall(r"Extended Data Table\s*(\d+)", tex)))
print("main caption{} blocks:", len(maincaps), [c[:36] for c in maincaps])
print("ED figs:", edfig, "ED tables:", edtab)
