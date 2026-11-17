# -*- coding: utf-8 -*-
"""F01_design_coverage.pdf, eight-persona edition.

Rows: one persona per row. Columns: two run families (simulation, comparator)
followed by five probe coverage columns taken verbatim from the handoff
coverage table. Every plotted number is read from the eight-persona handoff
CSVs at run time; nothing is imputed or hard-coded.

Style follows the five-persona original
(writing/data/论文交接_20261103_五人设/04_复现与核验/source_snapshot/
 experiment_eval/charts/coverage/paper_design/plot.py): Blues heatmap with
per-cell run counts, bold suptitle, footnote, pdf.fonttype 42. Labels are
English; the sequential Blues colormap is colour-blind safe.

Usage (from writing/latex/work):
    PYTHONIOENCODING=utf-8 python -I plot_f01.py
"""
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent                       # writing/latex/work
LATEX = ROOT.parent                                          # writing/latex
WRITING = LATEX.parent                                       # writing
HANDOFF = WRITING / "data" / "论文交接_20261111_八人设"
SIM_DATA = (HANDOFF / "详细版_对话与量表" / "01_论文分析与图表"
            / "八人设仿真" / "data")
HUM = HANDOFF / "类人验证完整汇总"
RUNS_CSV = SIM_DATA / "simulation_run_validation.csv"
COVERAGE_CSV = HUM / "八人设五项验证覆盖.csv"
BASELINE_CSV = HUM / "00_统一底表" / "coverage_overview.csv"
OUTPUT = LATEX / "figures" / "F01_design_coverage.pdf"

ROW_ORDER = ["林若宁", "周远航", "许芳华", "赵明远", "苏晴岚", "陈屿", "顾晨", "唐婉"]
ENGLISH = {"林若宁": "Lin Ruoning", "周远航": "Zhou Yuanhang", "许芳华": "Xu Fanghua",
           "赵明远": "Zhao Mingyuan", "苏晴岚": "Su Qinglan", "陈屿": "Chen Yu",
           "顾晨": "Gu Chen", "唐婉": "Tang Wan"}
PROBES = ["PatientHub", "PTC", "Emotion", "IMCS", "APES"]


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


# --- simulation runs and batch per persona (simulation_run_validation.csv) ---
sim_runs, batch_of = {}, {}
for row in read_rows(RUNS_CSV):
    persona = row["persona"]
    sim_runs[persona] = sim_runs.get(persona, 0) + 1
    batch_of[persona] = row["batch"]

# --- comparator (baseline) runs per persona (coverage_overview.csv) ---
base_runs = {row["persona"]: int(row["baseline_run_n"])
             for row in read_rows(BASELINE_CSV) if row.get("baseline_run_n")}

# --- probe coverage per persona x experiment (八人设五项验证覆盖.csv) ---
coverage, source_runs = {}, {}
for row in read_rows(COVERAGE_CSV):
    key = (row["persona"], row["experiment"])
    coverage[key] = float(row["coverage_percent"])
    source_runs[key] = int(row["source_runs"])

missing = [name for name in ROW_ORDER if name not in sim_runs or name not in base_runs]
assert not missing, f"personas missing from design tables: {missing}"
assert len(sim_runs) == 8 and set(sim_runs) == set(ROW_ORDER), sim_runs
for name in ROW_ORDER:
    assert sim_runs[name] == 40, (name, sim_runs[name])
    assert base_runs[name] == 25, (name, base_runs[name])
    for probe in PROBES:
        assert (name, probe) in coverage, (name, probe)
for probe in PROBES:  # source run count must agree across personas
    values = {source_runs[(name, probe)] for name in ROW_ORDER}
    assert len(values) == 1, (probe, values)

probe_src = {probe: source_runs[(ROW_ORDER[0], probe)] for probe in PROBES}
total_sim = sum(sim_runs.values())
total_base = sum(base_runs.values())

runs_block = np.array([[sim_runs[name], base_runs[name]] for name in ROW_ORDER], float)
probe_block = np.array([[coverage[(name, probe)] for probe in PROBES]
                        for name in ROW_ORDER], float)

# --- plot -------------------------------------------------------------------
plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "pdf.fonttype": 42,
})
fig, ax = plt.subplots(figsize=(12.8, 5.4), constrained_layout=True)

blues = plt.get_cmap("Blues")
ax.imshow(runs_block, cmap=blues, vmin=0, vmax=50, aspect="auto",
          extent=(-0.5, 1.5, 7.5, -0.5))
ax.imshow(probe_block, cmap=blues, vmin=0, vmax=100, aspect="auto",
          extent=(1.5, 6.5, 7.5, -0.5))

for y, name in enumerate(ROW_ORDER):
    ax.text(0, y, f"{sim_runs[name]} runs", ha="center", va="center", fontsize=12,
            color="white" if sim_runs[name] >= 35 else "#152b3b")
    ax.text(1, y, f"{base_runs[name]} runs", ha="center", va="center", fontsize=12,
            color="white" if base_runs[name] >= 35 else "#152b3b")
    for x, probe in enumerate(PROBES, start=2):
        value = coverage[(name, probe)]
        ax.text(x, y, f"{value:.1f}%", ha="center", va="center", fontsize=10.5,
                color="white" if value >= 65 else "#152b3b")

ax.set_yticks(range(8), [f"{ENGLISH[name]} / {batch_of[name]}" for name in ROW_ORDER])
ax.set_xticks(range(7), [
    "Simulation\n8 conditions × 5",
    "Comparator\n5 systems × 5",
    "PatientHub\ncoverage",
    "PTC\ncoverage",
    "Emotion\ncoverage",
    "IMCS\ncoverage",
    "APES\ncoverage",
])
ax.tick_params(axis="x", labelsize=9.5)
ax.axvline(1.5, color="#465264", lw=1.4)

header = ax.get_xaxis_transform()
ax.text(0.5, -0.30, "Run families (runs)", transform=header, ha="center", va="top",
        fontsize=11, fontweight="bold")
ax.text(4.0, -0.30, "Probe coverage (% of rated units)", transform=header,
        ha="center", va="top", fontsize=11, fontweight="bold")

fig.suptitle("Design coverage: eight-persona simulation with five behaviour probes",
             fontsize=16, fontweight="bold")
note = (
    f"{total_sim} simulation runs (8 personas × 8 conditions × 5) + {total_base} comparator "
    f"runs (8 × 5 systems × 5) = {total_sim + total_base} independent generated runs.\n"
    f"Probe columns are evaluations over the same runs, not additional samples: PatientHub, PTC "
    f"and Emotion score {probe_src['PatientHub']} simulation runs and IMCS and APES score "
    f"{probe_src['IMCS']} coded runs per persona; each cell shows coverage over rated items "
    "(PatientHub) or sessions (the rest), taken verbatim from the handoff coverage table.\n"
    "Each simulation or comparator cell is five independent outer runs (n = 5); no interval is "
    "plotted here and no patient-level or population-level inference is intended."
)
fig.text(.5, -.04, note, ha="center", va="top", fontsize=9.5, color="#465264")

OUTPUT.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(OUTPUT, bbox_inches="tight", pad_inches=0.2)
fig.savefig(ROOT / "preview_f01.png", bbox_inches="tight", pad_inches=0.2, dpi=140)
print("wrote", OUTPUT)
print("sim runs per persona:", {ENGLISH[k]: v for k, v in sim_runs.items()})
print("comparator runs per persona:", {ENGLISH[k]: v for k, v in base_runs.items()})
print("probe source runs:", probe_src)
print("coverage matrix (rows=personas, cols=%s):" % PROBES)
for name in ROW_ORDER:
    print(" ", ENGLISH[name], [round(coverage[(name, probe)], 2) for probe in PROBES])
