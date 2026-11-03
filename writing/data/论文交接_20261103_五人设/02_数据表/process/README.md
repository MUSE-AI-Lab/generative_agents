# 会谈级中间证据与字段解释

这些是从正式研究已生成分析表提取的中间层，保留真实身份、状态和分母；没有重新请求模型或重新判断标签。

| 表 | 统计单元与用途 |
| --- | --- |
| patienthub_session.csv | persona × session × aspect，17280行；status=ok才进入score均值，NA/error仍在表内。按group/outer_run/aspect可复算PatientHub run表。 |
| baseline_session.csv | 1200个物理会谈；ordinal是物理序号，cbt_session_id是CBT阶段，两者不等价；status、reason、transition_action和treatment_completed保留。duration_seconds按原报告口径保留，不作等硬件效率排名。 |
| emotional_session.csv | 达到≥8患者turn的合成会谈；full和phases向量顺序为positive/neutral/negative，phases顺序为early/middle/late；transition_count/edge_count给出相邻变化率分子分母。phase_turn_counts保留每场真实分段规模。JSON向量字段为合法JSON字符串。 |
| human_reference_session.csv | 固定参考会谈指标；同一来源同一ID跨四病例去重。Eeyore和HOPE仍分列，HOPE是重叠敏感性参考，不能相加成新增真人样本。 |
| imcs_session.csv | 1440场编码；overall_salience=overall_im_words/total_words×100，total_words是医患总词数；12场等权形成run值，随后5run等权。high_order只保留协议的高阶类型，0不等于无法观察。 |
| process_source_manifest.csv | 本轮所读取原表的精确路径、SHA-256与字节数；这些原表未修改。 |

`verification.json`逐病例验证PatientHub会谈→run、IMCS分子/分母→会谈→run。新表用于分析过程复核，不替代逐turn原始回答或完整Judge重评缓存。所有会谈仍嵌套于原outer run，不新增独立样本。
