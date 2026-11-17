# -*- coding: utf-8 -*-
"""Build work/figure-manifest.json for the eight-persona figure staging.

Every bytes value is read from the staged file at run time; swap/new entries
are additionally re-verified byte-identical to their source via sha256.
"""
import hashlib
import json
from datetime import datetime
from pathlib import Path

from pypdf import PdfReader

WORK = Path(__file__).resolve().parent
LATEX = WORK.parent
FIGS = LATEX / "figures"
HANDOFF = LATEX.parent / "data" / "论文交接_20261111_八人设"
SIM_FIG = (HANDOFF / "详细版_对话与量表" / "01_论文分析与图表"
           / "八人设仿真" / "figures")
HUM = HANDOFF / "类人验证完整汇总"
SUPP = HANDOFF / "补充实验_交接与统计"

SWAPS = [
    ("F02", "F02_phq9_change.pdf", SIM_FIG / "simulation_phq9_endpoint_change.pdf"),
    ("F03", "F03_bdi2_change.pdf", SIM_FIG / "simulation_bdi2_endpoint_change.pdf"),
    ("F04", "F04_measurement_stability.pdf", SIM_FIG / "simulation_snapshot_stability.pdf"),
    ("F05", "F05_short_scale_trajectory.pdf", SIM_FIG / "simulation_short_depression_trajectories.pdf"),
    ("F05b", "F05b_short_anxiety_trajectory.pdf", SIM_FIG / "simulation_short_anxiety_trajectories.pdf"),
    ("F06", "F06_symptom_items.pdf", SIM_FIG / "simulation_selected_item_changes.pdf"),
    ("F07", "F07_patienthub_dimensions.pdf", HUM / "01_PatientHub" / "figures" / "02_nine_aspects.pdf"),
    ("F08", "F08_valence_reference.pdf", HUM / "03_Emotional_Dynamics" / "figures" / "01_js_windows.pdf"),
    ("F09", "F09_emotional_dynamics.pdf", HUM / "03_Emotional_Dynamics" / "figures" / "03_phase_composition.pdf"),
    ("F09b", "F09b_label_trajectory.pdf", HUM / "03_Emotional_Dynamics" / "figures" / "02_label_trajectory.pdf"),
    ("F10", "F10_ptc_supplement.pdf", HUM / "02_PTC" / "figures" / "01_js_windows.pdf"),
    ("F11", "F11_imcs_process.pdf", HUM / "04_IMCS" / "figures" / "02_primary_and_high_order.pdf"),
    ("F12", "F12_evaluation_coverage.pdf", HUM / "figures" / "coverage.pdf"),
]
NEWS = [
    ("F13", "F13_apes_primary.pdf", HUM / "05_APES" / "figures" / "apes_change_and_coverage.pdf"),
    ("F16", "F16_g1_stratified.pdf", HUM / "01_PatientHub" / "figures" / "01_g1_stratified_contrasts.pdf"),
]
REPLOTS = [
    ("F01", "F01_design_coverage.pdf", WORK / "plot_f01.py",
     "matrix replotted from simulation_run_validation.csv + coverage_overview.csv "
     "(baseline_run_n) + 八人设五项验证覆盖.csv; English labels, Blues colour-blind-safe "
     "colormap, pdf.fonttype 42; verified with pypdf text extraction: title, 8 persona/batch "
     "row labels, '40 runs'/'25 runs' cells, all 40 coverage percentages match the CSV "
     "(e.g. 97.1/86.2/100.0/87.5, 97.5/89.8/100.0/70.6, 99.3/88.1/99.7/87.5); footnote "
     "totals 320+200=520 computed from the tables"),
    ("F14", "F14_judge_agreement.pdf", SUPP / "replot_figures.py",
     "produced by the handoff script replot_figures.py (copied to work/, run with "
     "python -I, --format pdf) from data/figure_data/06_judge_agreement.csv; all 15 "
     "same/n_paired cell labels from the CSV found in the PDF text; rendered PNG visual "
     "check: both comparison panels, 8 persona rows, 11 construct columns and Chinese "
     "glyphs all render correctly"),
    ("F15", "F15_oe_order.pdf", SUPP / "replot_figures.py",
     "produced by the handoff script replot_figures.py (copied to work/, run with "
     "python -I, --format pdf) from data/figure_data/02_oe_order.csv; Sino-digit mixed "
     "annotation strings are not extractable from the Type-3 PDF text layer, so the check "
     "is a rendered-PNG visual one: 8 persona panels, scope rows, stacked state bars, "
     "reversal counts and Chinese glyphs all render correctly and match the source PNG style"),
]


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


entries = []
for slot, name, source, *note in SWAPS + NEWS + [*REPLOTS]:
    target = FIGS / name
    mode = "swap" if not note else ("new" if (slot, name, source) in NEWS else "replot")
    if (slot, name, source) in NEWS:
        mode = "new"
    size = target.stat().st_size
    pages = len(PdfReader(target).pages)
    if mode in ("swap", "new"):
        identical = sha256(target) == sha256(source)
        check = {"pdf_pages": pages, "bytes": size, "byte_identical_to_source": identical,
                 "source_bytes": source.stat().st_size, "sha256": sha256(target),
                 "result": "pass" if identical and size > 10240 else "FAIL"}
    else:
        check = {"pdf_pages": pages, "bytes": size, "method": note[0],
                 "result": "pass" if size > 10240 and pages >= 1 else "FAIL"}
    entries.append({
        "slot": slot,
        "target": str(name),
        "source": str(source),
        "bytes": size,
        "mode": mode,
        "check": check,
    })

entries.sort(key=lambda item: item["target"])

expected = sorted(["F01_design_coverage.pdf", "F02_phq9_change.pdf", "F03_bdi2_change.pdf",
                   "F04_measurement_stability.pdf", "F05_short_scale_trajectory.pdf",
                   "F05b_short_anxiety_trajectory.pdf", "F06_symptom_items.pdf",
                   "F07_patienthub_dimensions.pdf", "F08_valence_reference.pdf",
                   "F09_emotional_dynamics.pdf", "F09b_label_trajectory.pdf",
                   "F10_ptc_supplement.pdf", "F11_imcs_process.pdf",
                   "F12_evaluation_coverage.pdf", "F13_apes_primary.pdf",
                   "F14_judge_agreement.pdf", "F15_oe_order.pdf", "F16_g1_stratified.pdf"])
present = sorted(path.name for path in FIGS.glob("*.pdf"))
verification = {
    "command": "ls figures/*.pdf (via glob) + stat size check",
    "expected_count": len(expected),
    "actual_count": len(present),
    "expected_files": expected,
    "actual_files": present,
    "missing": [name for name in expected if name not in present],
    "unexpected": [name for name in present if name not in expected],
    "all_above_10KB": all((FIGS / name).stat().st_size > 10240 for name in expected),
    "sizes_ok_note": "task text said 17 expected PDFs, but its own slot list enumerates "
                     "A(13) + B(3) + C(2) = 18 files; all 18 are staged and verified",
}

manifest = {
    "generated": datetime.now().isoformat(timespec="seconds"),
    "figures_dir": str(FIGS),
    "tex_files_touched": False,
    "modes": {"swap": "byte-identical copy over the existing figure (class A)",
              "replot": "redrawn vector PDF from in-package data (class B)",
              "new": "newly added copy, no prior file (class C)"},
    "entries": entries,
    "verification": verification,
}

out = WORK / "figure-manifest.json"
out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
print("wrote", out)
for entry in entries:
    print(f"{entry['slot']:>5} {entry['mode']:>6} {entry['bytes']:>7} B "
          f"{entry['check']['result']:>4} {entry['target']}")
print("verification:", {k: v for k, v in verification.items()
                        if k in ("expected_count", "actual_count", "missing",
                                 "unexpected", "all_above_10KB")})
