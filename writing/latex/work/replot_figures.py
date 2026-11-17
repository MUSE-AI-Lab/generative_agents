#!/usr/bin/env python3
"""Redraw the six report figures from their exported CSV tables."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data/figure_data"


def read(name):
    with (DATA / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def by_person(rows):
    people = defaultdict(list)
    for row in sorted(rows, key=lambda row: int(row["persona_order"])):
        people[row["persona"]].append(row)
    return people


def panel_grid(rows):
    figure, axes = plt.subplots(2, 4, figsize=(17.5, 9.5), sharey=True, layout="constrained")
    panels = list(zip(axes.flat, by_person(rows).items()))
    return figure, panels


def method_axes(axis, rows, title, xlabel):
    labels = {int(row["method_order"])-1: row["method_label"] for row in rows}
    axis.set_yticks(sorted(labels), [labels[index] for index in sorted(labels)])
    axis.set(title=title, xlabel=xlabel, ylim=(5.6, -.6))
    axis.grid(axis="x", alpha=.17)


def coverage():
    rows = read("01_coverage")
    figure, panels = panel_grid(rows)
    for axis, (name, group) in panels:
        for row in group:
            y = int(row["method_order"])-1
            axis.scatter(float(row["coverage_fraction"]), y, color=row["method_color"], s=44)
            axis.text(.02, y-.22, f"{row['analyzable_sessions']}/{row['source_sessions']} 场，{row['source_runs']} 轮", fontsize=8)
        method_axes(axis, group, name, "可分析会谈比例")
        axis.set_xlim(-.02, 1.04)
    return figure


def order_check():
    rows = read("02_oe_order")
    figure, panels = panel_grid(rows)
    legend = {}
    for axis, (name, group) in panels:
        labels = {}
        for row in group:
            y = int(row["scope_order"])-1
            axis.barh(y, float(row["fraction"]), left=float(row["left_fraction"]),
                      color=row["state_color"], edgecolor="#333333", linewidth=.4)
            if y not in labels:
                axis.text(.02, y+.33, f"反转 {row['reversals']}/{row['pairs']} 对", fontsize=8)
            labels[y] = row["scope_label"]
            legend[row["state_label"]] = row["state_color"]
        axis.set_yticks(sorted(labels), [labels[index] for index in sorted(labels)])
        axis.set(title=name, xlabel="材料对比例", xlim=(0, 1.02), ylim=(2.8, -.7))
    figure.legend([Patch(color=color) for color in legend.values()], list(legend),
                  loc="outside lower center", ncols=6)
    return figure


def interval_panels(filename, value, xlabel, grouping_label, xlim):
    rows = read(filename)
    figure, panels = panel_grid(rows)
    markers = {}
    for axis, (name, group) in panels:
        for row in group:
            markers[row[grouping_label]] = row["marker"]
            if row[value] == "":
                continue
            y = int(row["method_order"])-1+float(row["point_offset"])
            color = row["method_color"]
            if row["ci95_lower"] != "" and row["ci95_upper"] != "":
                axis.hlines(y, float(row["ci95_lower"]), float(row["ci95_upper"]), color=color, lw=1, alpha=.7)
            axis.scatter(float(row[value]), y, marker=row["marker"], color=color, s=40)
        method_axes(axis, group, name, xlabel)
        axis.set_xlim(*xlim)
    figure.legend([Line2D([], [], marker=marker, color="#333333", linestyle="none") for marker in markers.values()],
                  list(markers), loc="outside lower center", ncols=2)
    return figure


def information():
    rows = read("04_rf_information")
    figure, panels = panel_grid(rows)
    for axis, (name, group) in panels:
        for row in group:
            y = int(row["method_order"])-1
            if row["mean_F_minus_R"] != "":
                axis.scatter(float(row["mean_F_minus_R"]), y, color=row["method_color"], s=44)
            axis.text(.02, y-.22, f"可配对 {row['paired_windows']}/{row['planned_windows']} 场，{row['paired_runs']} 轮",
                      transform=axis.get_yaxis_transform(), fontsize=8)
        method_axes(axis, group, name, "两种背景的得分差 F−R（百分点）")
        axis.axvline(0, color="#666666", lw=.8)
    limits = [axis.get_xlim() for axis, _ in panels]
    for axis, _ in panels:
        axis.set_xlim(min(low for low, _ in limits), max(high for _, high in limits))
    return figure


def agreement():
    rows = read("06_judge_agreement")
    figure, axes = plt.subplots(2, 1, figsize=(16, 11), layout="constrained")
    cmap = plt.get_cmap("cividis").copy()
    cmap.set_bad("#eeeeee")
    for index, axis in enumerate(axes, 1):
        group = [row for row in rows if int(row["comparison_order"]) == index]
        people = {int(row["persona_order"]): row["persona"] for row in group}
        constructs = {int(row["construct_order"]): row["construct_label"] for row in group}
        values = np.full((len(people), len(constructs)), np.nan)
        for row in group:
            y, x = int(row["persona_order"])-1, int(row["construct_order"])-1
            value = float(row["agreement"]) if row["agreement"] else np.nan
            values[y, x] = value
            label = f"{row['same']}/{row['n_paired']}" if np.isfinite(value) else "NA"
            axis.text(x, y, label, ha="center", va="center",
                      color="white" if value < .55 else "black", fontsize=9)
        image = axis.imshow(values, vmin=0, vmax=1, cmap=cmap, aspect="auto")
        axis.set(title=group[0]["comparison_label"],
                 yticks=range(len(people)), yticklabels=[people[key] for key in sorted(people)],
                 xticks=range(len(constructs)), xticklabels=[constructs[key] for key in sorted(constructs)])
        axis.tick_params(axis="x", labelrotation=24)
    figure.colorbar(image, ax=axes, fraction=.025, label="同判比例")
    return figure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("redrawn_figures"))
    parser.add_argument("--format", choices=("png", "svg", "pdf"), default="png")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    installed = {font.name for font in font_manager.fontManager.ttflist}
    preferred = ["Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", "Source Han Sans SC",
                 "SimHei", "Droid Sans Fallback"]
    plt.rcParams["font.family"] = ["DejaVu Sans"] + [name for name in preferred if name in installed]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["axes.spines.top"] = False
    plt.rcParams["axes.spines.right"] = False
    charts = [
        ("01_coverage", "可用于发言分类分析的会谈", coverage),
        ("02_oe_order", "原版与事实冲突版交换顺序后的选择", order_check),
        ("03_ptc_reference_distance", "发言构成与参考材料的距离",
         lambda: interval_panels("03_ptc_reference_distance", "sqrt_js_ln", "√JS 距离", "matching_label", (0, .84))),
        ("04_rf_information", "两种问题背景下的评分差", information),
        ("05_ptc_composition", "探索反思与寒暄流程类发言的比例",
         lambda: interval_panels("05_ptc_composition", "mean", "生成轮次等权的发言比例", "label_name", (-.02, 1.02))),
        ("06_judge_agreement", "评分完全相同的材料比例", agreement),
    ]
    for stem, title, draw in charts:
        figure = draw()
        figure.suptitle(title, fontsize=16)
        destination = args.output / (stem + "." + args.format)
        figure.savefig(destination, dpi=180, facecolor="white")
        plt.close(figure)
        print(destination)


if __name__ == "__main__":
    main()
