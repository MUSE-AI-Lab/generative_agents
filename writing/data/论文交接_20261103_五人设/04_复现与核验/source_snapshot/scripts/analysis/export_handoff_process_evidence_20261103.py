#!/usr/bin/env python3
"""Read-only session evidence supporting the detailed manuscript handoff."""
import argparse
import csv
import hashlib
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path
from extract_paper_handoff_humanlike_20261103 import CASES

ROOT = Path(__file__).resolve().parents[2]

def save_csv(path, rows):
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=keys);w.writeheader()
        w.writerows({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v for k,v in row.items()} for row in rows)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    tables=defaultdict(list);sources=[];reference={};checks=[]
    def read(path):
        source=ROOT/path;data=source.read_bytes()
        sources.append({'path':str(path),'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)})
        return json.loads(data)
    for batch,persona,study,analysis,imcs_analysis,baseline,imcs_study in CASES:
        ap=Path(analysis);ip=Path(imcs_analysis);base={'batch':batch,'persona':persona,'study_id':study}
        hub=read(ap/'patienthub_session.json')
        assert len(hub)==4320
        tables['patienthub_session'] += [{**base,**row} for row in hub]
        by_run=defaultdict(list)
        for row in hub:
            if row['status']=='ok':by_run[(row['group'],row['outer_run'],row['aspect'])].append(row['score'])
        for row in read(ap/'patienthub_run.json'):
            values=by_run[(row['group'],row['outer_run'],row['aspect'])]
            if values:assert math.isclose(statistics.mean(values),row['score_mean'],abs_tol=1e-12)
        sessions=read(ap/'session_dynamics.json')
        for row in sessions:
            if row['group'] in ['Eeyore','HOPE']:
                key=(row['group'],row['run'],row['session'])
                if key in reference:assert reference[key]==row, ('Reference changed',key)
                reference[key]=row
            else:tables['emotional_session'].append({**base,**row})
        runtime=read(ap/'runtime_by_session.json');assert len(runtime)==300
        tables['baseline_session'] += [{**base,**row} for row in runtime]
        metrics=read(ip/'session_metrics.json');assert len(metrics)==360
        rows=[]
        for r in metrics:
            m=r['primary']
            row={**base,'imcs_study_id':imcs_study,**{k:r.get(k) for k in ['id','group','run_alias','repeat','ordinal','stage','phase','status','observability','coded','observable','error_kind','patient_turns','patient_chars','doctor_chars']},'total_words':m['total_words'],'patient_words':m['patient_words'],'overall_im_words':m['word_counts']['overall'],'high_order_im_words':m['word_counts']['high_order'],'overall_salience':m['salience']['overall'],'high_order_salience':m['salience']['high_order'],'formal_events':m['formal_events'],'effective_event_ids':m['effective_event_ids'],'doctor_included_word_share':m.get('doctor_included_word_share')}
            if row['total_words']:
                assert math.isclose(row['overall_im_words']/row['total_words']*100,row['overall_salience'],abs_tol=1e-10)
            rows.append(row)
        tables['imcs_session'] += rows
        for r in read(ip/'extended_runs.json'):
            selected=[x['overall_salience'] for x in rows if x['run_alias']==r['run_alias']]
            assert len(selected)==12
            assert math.isclose(statistics.mean(selected),r['primary'],abs_tol=1e-10)
        checks.append({'persona':persona,'patienthub_session_to_run':'passed','imcs_numerator_and_session_to_run':'passed','baseline_sessions':len(runtime),'patienthub_scoring_rows':len(hub),'imcs_sessions':len(rows),'eligible_emotional_sessions':sum(x.get('persona')==persona for x in tables['emotional_session'])})
    tables['human_reference_session']=list(reference.values())
    for name,rows in tables.items():save_csv(a.out/(name+'.csv'),rows)
    save_csv(a.out/'process_source_manifest.csv',sources)
    (a.out/'verification.json').write_text(json.dumps({'status':'passed','new_api_calls':0,'source_tables':len(sources),'output_rows':{k:len(v) for k,v in tables.items()},'case_checks':checks},ensure_ascii=False,indent=2))
    (a.out/'README.md').write_text('''# 会谈级中间证据与字段解释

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
''',encoding='utf-8')
    print((a.out/'verification.json').read_text())

if __name__=='__main__':main()
