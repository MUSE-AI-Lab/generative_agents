# 六张图的重画数据

这些 CSV 按八人总报告原图使用的筛选条件拆开。每行对应一个点、一段柱子或一个热图格。CSV 使用 UTF-8 BOM。`persona_order` 和 `method_order` 从 1 起，保留原图面板和方法顺序。小数比例范围为 0–1。`ci95_lower` 和 `ci95_upper` 是原图置信线段的两端，可直接绘线。空白数值保留原来的缺失状态。

|文件|行数|一行代表什么|画图时使用的列和单位|
|---|---|---|---|
|`01_coverage.csv`|48|每个人设和方法|`coverage_fraction` 是可分析场次除以全部场次。`analyzable_sessions`、`source_sessions`、`source_runs` 用作图中文字。只用 PTC。|
|`02_oe_order.csv`|55|每个人设、评审材料范围和换序状态的一段横柱|`fraction` 作宽度，`left_fraction` 作起点，`state_color` 作颜色。用 `scope_order` 和 `state_order` 排列。每个范围的 `pairs`、`planned_pairs`、`reversals` 在该柱的各段重复保留。每人主评审全部计划12对，两个共有范围均计划6对。按解析有效的共同材料计算。|
|`03_ptc_reference_distance.csv`|96|每个人设、方法和一种匹配口径|`sqrt_js_ln` 是用自然对数计算的 √JS 距离。`matching` 区分原描述口径与共同支持限制。`marker` 与 `point_offset` 对应原图圆点、方点和位置偏移。线段来自按独立轮次和参考来源簇重抽样的描述性95%区间。固定使用 PTC、全部冻结参考和全场。|
|`04_rf_information.csv`|48|每个人设和方法的共同会谈窗口均值|`mean_F_minus_R` 已是百分点，直接画。`mean_R`、`mean_F` 来自同一组配对窗口。`paired_windows`、`planned_windows`、`paired_runs` 标注有效窗口数、计划窗口数和有效轮次。两行缺失点保持空白，原图无区间。|
|`05_ptc_composition.csv`|96|每个人设、方法和 T 或 F|`mean` 是先按会谈汇总再按独立轮次等权的类别比例。`n_units` 是参与估计的轮次数，原描述性95%区间为 `ci95_lower` 至 `ci95_upper`。`05_ptc_composition_all_labels.csv` 另保留 P/T/C/F 四类，共192行，`used_in_figure` 标出原图使用的类别。|
|`06_judge_agreement.csv`|176|每个人设、评估项目和一种一致性比较|颜色用 `agreement`，格内文字用 `same/n_paired`。`comparison_order` 分开画主评审两次和主评审第一次对 Qwen。每种比较都使用三次结果共同有效的材料，最多每人6场，逐项目看 `triple_common_n`。原图无区间。|

图1来自 `data/flat/coverage_by_persona.csv`，图2来自 `data/flat/swap_scope_by_persona.csv`，图3来自 `data/flat/reference_distances_flat.csv`，图4来自 `data/flat/rf_by_persona.csv`。图5拆自 `data/tables/b_group_metrics.csv` 的 `full`，已和绘图读取的 `data/analysis.json` 的同字段逐行核对。图6来自 `data/flat/reliability_by_persona.csv`。这些统计按原材料和口径重排，可用原表继续查分母、缺失和下一级明细。
