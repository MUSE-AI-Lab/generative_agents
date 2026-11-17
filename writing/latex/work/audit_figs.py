# -*- coding: utf-8 -*-
"""审计 includegraphics 与图表环境计数。"""
import re, os

TEX = r"D:/CarrieOu/04-Experiments/20260126-GenerativeAgentsCN/generative_agents/writing/latex/nmh-manuscript.tex"
FIGDIR = r"D:/CarrieOu/04-Experiments/20260126-GenerativeAgentsCN/generative_agents/writing/latex"
tex = open(TEX, encoding="utf-8").read()

figs = re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", tex)
print("includegraphics count:", len(figs))
for f in figs:
    p = os.path.join(FIGDIR, f)
    print(("OK " if os.path.exists(p) else "MISSING ") + f)

figenvs = re.findall(r"\\begin\{(figure\*?|table\*?|tableorg)\}", tex)
from collections import Counter
print("env counts:", Counter(figenvs))

edfigs = sorted(set(re.findall(r"Extended Data Fig\.\s*(\d+)", tex)))
edtabs = sorted(set(re.findall(r"Extended Data Table\s*(\d+)", tex)))
print("ED Fig mentions:", edfigs)
print("ED Table mentions:", edtabs)

# caption-block titles
for m in re.finditer(r"\\parbox\{\\textwidth\}\{\\footnotesize\\textbf\{([^}]+)\}", tex):
    print("CAPTION:", m.group(1))
# regular captions
for m in re.finditer(r"\\caption\{([^}]{0,60})", tex):
    print("caption{}:", m.group(1))
