#!/usr/bin/env python3
"""Build a compact, offline, self-verifying manuscript evidence package."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAME = '论文交接_20261103_五人设'

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def write(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(value,encoding='utf-8')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--staging-root',type=Path,required=True)
    parser.add_argument('--sim-dir',type=Path,required=True)
    parser.add_argument('--human-dir',type=Path,required=True)
    parser.add_argument('--sim-fig-dir',type=Path,required=True)
    parser.add_argument('--human-fig-dir',type=Path,required=True)
    parser.add_argument('--editorial-dir',type=Path,required=True)
    args=parser.parse_args()
    package=args.staging_root/NAME
    package.mkdir(parents=True,exist_ok=False)
    provenance=[]
    def copy(source,relative):
        source=Path(source); target=package/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source,target)
        provenance.append({'package_path':str(relative),'source_path':str(source),'sha256':sha(source),'bytes':source.stat().st_size})
    for label,directory in [('simulation',args.sim_dir),('humanlike',args.human_dir)]:
        for path in sorted(directory.glob('*.csv')):
            copy(path,Path('02_数据表')/label/path.name)
        for path in sorted(directory.glob('*.md')):
            copy(path,Path('00_导读')/path.name)
        for path in sorted(directory.glob('*verification.json')):
            copy(path,Path('04_复现与核验')/(label+'_'+path.name))
    for path in sorted(args.editorial_dir.glob('*')):
        if path.is_file(): copy(path,Path('00_导读')/path.name)
    sim_names={'simulation_phq9_endpoint_change':'F02_phq9_change','simulation_bdi2_endpoint_change':'F03_bdi2_change','simulation_snapshot_stability':'F04_measurement_stability','simulation_short_scale_trajectories':'F05_short_scale_trajectory','simulation_selected_item_changes':'F06_symptom_items'}
    for source_dir in [args.sim_fig_dir,args.human_fig_dir]:
        for path in sorted(source_dir.iterdir()):
            if path.suffix in ['.png','.pdf']:
                stem=sim_names.get(path.stem,path.stem)
                copy(path,Path('01_论文图表')/(stem+path.suffix))
    copy(args.sim_fig_dir/'figure_selection.md',Path('00_导读/仿真图注与未画图.md'))
    copy(args.human_fig_dir/'design_coverage.csv',Path('02_数据表/design_coverage.csv'))
    attachments=json.loads((args.human_dir/'recommended_attachments.json').read_text())
    for attachment in attachments:
        src=ROOT/attachment['source']
        copy(src,Path('03_关键证据/humanlike')/attachment['persona']/src.parent.name/src.name)
    with (args.sim_dir/'source_files_sha256.csv').open(encoding='utf-8-sig') as handle:
        for row in csv.DictReader(handle):
            if row['kind'] in ['protocol','collection_manifest','effective_protocol','recovery_manifest']:
                src=Path(row['path'])
                # Unique digest prefix retains original filenames and avoids any collision.
                copy(src,Path('03_关键证据/simulation')/(row['sha256'][:10]+'_'+src.name))
    # Include only the new scripts and necessary chart dependencies, not an entire repository.
    sources=[ROOT/'scripts/analysis/export_paper_handoff_simulation_20261103.py',ROOT/'scripts/analysis/extract_paper_handoff_humanlike_20261103.py',Path(__file__),ROOT/'scripts/analysis/render_paper_handoff_humanlike_20261103.py']
    sources += list(ROOT.glob('experiment_eval/charts/humanlike/paper_*/**/*.py'))
    sources += list(ROOT.glob('experiment_eval/charts/coverage/paper_*/**/*.py'))
    sources += [ROOT/'experiment_eval/charts/shared/paper_handoff.py',ROOT/'experiment_eval/charts/shared/plotting.py',ROOT/'experiment_eval/schema.py']
    # Simulation source list is supplied explicitly by its rendering verification.
    chart_info=json.loads((args.sim_fig_dir/'figure_verification.json').read_text())
    for value in chart_info.get('code_files',[]):
        sources.append(ROOT/value)
    for src in sorted(set(sources)):
        if src.is_file(): copy(src,Path('04_复现与核验/source_snapshot')/src.relative_to(ROOT))
    for init in ['experiment_eval/__init__.py','experiment_eval/charts/__init__.py','experiment_eval/charts/coverage/__init__.py','experiment_eval/charts/humanlike/__init__.py','experiment_eval/charts/shared/__init__.py','experiment_eval/charts/outcomes/__init__.py','experiment_eval/charts/reliability/__init__.py','experiment_eval/charts/symptoms/__init__.py']:
        write(package/'04_复现与核验/source_snapshot'/init,'# Minimal standalone plotting namespace.\n')
    write(package/'04_复现与核验/README.md', '''# 核验与复算

在解压后的目录运行 `python 04_复现与核验/verify_handoff.py`。只需Python标准库；核对包内全部文件SHA-256、独立run数量、状态守恒，以及从快照长表复算80行终点均值与95% t区间。

原存档不随包复制。`02_数据表/simulation/source_files_sha256.csv` 和 `02_数据表/humanlike/source_manifest.csv` 列出实际输入的服务器路径、hash和字节数；这是回源索引，不表示原文件均已打包。`source_selection.csv` 是实际复制到包内的来源映射。恢复/完成/协议的小文件原样保存在`03_关键证据`；里面的历史绝对路径、旧日期和失败状态未改写。

`source_snapshot`保留本次提取和绘图代码供方法审阅。提取脚本仍依赖原仓库与原存档；它不是完整环境镜像。表格和图片可独立阅读，默认核验无需原环境、模型或API。

类人验证与设计7图可以在安装pandas、numpy、matplotlib、fonttools以及中文字体的Python环境离线重画：

```sh
python 04_复现与核验/source_snapshot/scripts/analysis/render_paper_handoff_humanlike_20261103.py --input-dir 02_数据表/humanlike --out-dir 重绘_类人图
```

仿真图的绘图源代码与原仓库入口见代码清单；提取使用llm-depression环境，不复测历史量表。新的分析方案应使用新的analysis_id，不能改写本包文件后仍使用旧SHA。
''')
    copy(ROOT/'scripts/audit/verify_five_persona_handoff_20261103.py',Path('04_复现与核验/verify_handoff.py'))
    figs=sorted((package/'01_论文图表').glob('*.png'))
    assert len(figs)==12, len(figs)
    captions={
      'F01':('设计覆盖','02_数据表/design_coverage.csv','独立生成共300run；评价子集不重复计数。'),
      'F02':('PHQ-9变化','02_数据表/simulation/simulation_endpoint_summary.csv','Δ=S12−T0；n=5，95% t CI，负值为下降。'),
      'F03':('BDI-II变化','02_数据表/simulation/simulation_endpoint_summary.csv','同run变化后跨run聚合；人设与批次分开描述。'),
      'F04':('测量稳定性','02_数据表/simulation/simulation_measurement_stability_summary.csv','快照内K次生成SD，不是run间SD；四量表各自量纲。'),
      'F05':('短量表过程','02_数据表/simulation/simulation_trajectory_summary.csv','G1/G2/G4/G7按研究角色预选；均值及95% t CI；S标签不等于统一耗时。'),
      'F06':('条目变化（附录）','02_数据表/simulation/simulation_item_changes_by_run.csv','G1/G4/G7，按量表原编号；n=5，无条目显著性推断。'),
      'F07':('PatientHub九构念','02_数据表/humanlike/patienthub_group.csv','run等权均值；1–5分；有效分母、CI、NA/error见CSV，不合成总分。'),
      'F08':('Valence参考距离','02_数据表/humanlike/alignment_group.csv','首1–8患者位置，均值及原bootstrap 95% CI；Eeyore主分析、HOPE敏感性。'),
      'F09':('情绪动态','02_数据表/humanlike/dynamics_group.csv','分布与会谈内early→late变化；下排均值及bootstrap 95% CI，不是疗程改善。'),
      'F10':('PTC风格（附录）','02_数据表/humanlike/alignment_group.csv','kind=ptc；相同窗口与参考；辅助风格诊断，不作整体类人排名。'),
      'F11':('IMCS过程','02_数据表/humanlike/imcs_group.csv','IM salience与疗程late−early；均值±run间1 SD，不是CI；每格n=5。'),
      'F12':('评分和准入覆盖','02_数据表/humanlike/coverage.csv','PatientHub全部会谈；PTC/Emotion只纳入≥8患者turn；同时查看quality_summary.csv。')}
    index=['# 图表索引与可直接使用的图注','', '全部图为本次从核验后的数据表离线重绘，提供300dpi PNG与矢量PDF。论文主图可先选F01–F03、F07–F09；F04/F05/F11依研究问题选用，F06/F10/F12优先补充材料。各人设分开，未合并n。','']
    html=['<!doctype html><html lang="zh"><meta charset="utf-8"><title>五人设论文图册</title><style>body{font-family:Arial,sans-serif;max-width:1300px;margin:40px auto;padding:0 24px;color:#263447}img{width:100%;border:1px solid #ddd}section{margin-bottom:48px}p{line-height:1.7}</style><h1>五人设论文图册</h1><p>12张精选图 · 200次仿真 + 100次baseline生成 · 各条件n=5 · 2026-11-03</p>']
    for fig in figs:
        ident=fig.stem[:3];title,table,caption=captions[ident]
        index += [f'## {ident} {title}','',caption,'',f'[PNG](../01_论文图表/{fig.name}) · [PDF](../01_论文图表/{fig.stem}.pdf) · [绘图数据](../{table})','']
        html += [f'<section><h2>{ident} {title}</h2><p>{caption}</p><a href="01_论文图表/{fig.stem}.pdf">矢量PDF</a> · <a href="{table}">CSV数据</a><img src="01_论文图表/{fig.name}"></section>']
    index += ['## 未生成的图及原因','','- 汇报价值低：逐run/by_repeat图库，保留run级表即可复核。','- 重复：同终点额外箱线图、柱状图、五套旧图；12图各有不同问题。','- 设计不足：临床优越性、跨人设总体疗效、网络、SHAP与综合排名；每格n=5，存在批次/环境混杂。','- 字段缺失：真实疗程耗时、延迟随访、苏晴岚baseline/验证；保持待补，不插值。','']
    write(package/'00_导读/图表索引与图注.md','\n'.join(index))
    write(package/'图册.html','\n'.join(html)+'</html>')
    write(package/'README.md','''# 五个人设论文交接精简包

整理日期：2026-11-03（北京时间）。覆盖0929林若宁、1024周远航、1025许芳华、1101赵明远与苏晴岚的200次独立仿真，以及前四个人设的100次正式baseline生成和已有四项类人/过程验证。**12张新汇总图（PNG+PDF）、可复算CSV、方法与写作说明、必要完成/恢复凭证**。原始存档和旧交接包未改动；本次新增模型/API调用为0。

## 从哪里开始

1. 打开[图册.html](图册.html)浏览全部图；论文排版使用`01_论文图表/`的PDF或PNG。
2. 阅读[图表索引与图注](00_导读/图表索引与图注.md)、[仿真数据导读](00_导读/仿真数据导读.md)和`00_导读/`中的方法、主张与边界说明。
3. `02_数据表/simulation/`保留200run/2800快照量表单元、终点与条目数据；`02_数据表/humanlike/`保留100baseline身份与四人设各评价的run级/汇总表。
4. `03_关键证据/`是筛选的小型协议/完成/恢复文件；[核验说明](04_复现与核验/README.md)解释如何核对hash及复算。

| 人设 / 存档 | 仿真 | 正式baseline | PatientHub / PTC / Emotion | IMCS v1.1 |
|---|---:|---:|---:|---:|
| 林若宁 / 0929 | 40run | 25run / 300场 | 40run / 480场候选 | 30run / 360场 |
| 周远航 / 1024 | 40run | 25run / 300场 | 40run / 480场候选 | 30run / 360场 |
| 许芳华 / 1025 | 40run | 25run / 300场 | 40run / 480场候选 | 30run / 360场 |
| 赵明远 / 1101 | 40run | 25run / 300场 | 40run / 480场候选 | 30run / 360场 |
| 苏晴岚 / 1101 | 40run | 待补 | 待补 | 待补 |

仿真每人设8条件×5run；baseline每人设5方法×5run。PatientHub/PTC/Emotion选择G1/G4/G7加五种baseline；IMCS选择G1加五种baseline。评价列属于已有生成run的子集，不能相加。PTC/Emotion会谈还须满足≥8患者turn，实际准入与NA/error见F12和CSV。五个合成人设不是五个真人样本，重复生成也不是新增患者。

## 写作时先保留的结论边界

- G1在五人设BDI-II均值均下降，但PHQ-9方向不一致；苏晴岚G1变化很小，区间跨0。不能写成所有人设统一改善或完整模型全面优胜。
- 量表变化、PatientHub构念、情绪距离和IMCS测量不同对象，分别报告，不合成“类人总分”或临床疗效排名。
- 每个persona×条件n=5，快照K=10/5是测量重复。跨批次人设/模型服务环境混杂，按人设分面解释。
- 1101使用有效恢复manifest，1025复评恢复与原失败记录可追溯；恢复不增加独立n。赵明远只纳入`tp2kv3g`最终正式baseline批次。
- 苏晴岚验证明确待补；赵明远IMCS固定语义抽查0/18，不能称已完成人工语义验证。NA、终态错误、Doctor异常和未知费用均保留。

## 精简范围

保留能复核本文图表的快照/run级数据、紧凑统计、来源hash和关键身份凭证。大型checkpoint、全量会谈、API请求响应、缓存、权重、重复旧图、失败attempt全量目录留在服务器；精确来源见source清单。该包支持论文阅读、作图和汇总复核，完整历史重评或仿真续跑仍需原仓库/存档。

原manifest不改写，部分历史绝对路径只用于服务器回源。所有正文导航与图表链接均指向包内。未生成逐run图库（价值低）、重复图型（冗余）、网络/因果排名（设计不足）和缺失随访等图（无真实字段）；详见图表索引。
''')
    manifest={'analysis_id':'a20261103_01','study':'paper_handoff_five_personas','date_timezone':'2026-11-03 Asia/Shanghai','command':' '.join(sys.argv),'python':sys.version,'git_head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'working_tree_note':'已有未提交变更；本次所用源码以包内SHA-256为准','input_scope':['0929/LRN','1024/ZYH','1025/XFH','1101/ZMY','1101/SQL'],'n_simulation':200,'n_baseline':100,'n_figures':12,'new_api_calls':0,'cost_cny_this_analysis':0,'archive_is_resume_image':False}
    write(package/'04_复现与核验/analysis_manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
    with (package/'04_复现与核验/source_selection.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['package_path','source_path','sha256','bytes']);writer.writeheader();writer.writerows(provenance)
    inventory=[]
    for path in sorted(package.rglob('*')):
        if path.is_file(): inventory.append({'path':str(path.relative_to(package)),'bytes':path.stat().st_size,'sha256':sha(path)})
    write(package/'04_复现与核验/file_manifest.json',json.dumps(inventory,ensure_ascii=False,indent=2))
    subprocess.run([sys.executable,str(package/'04_复现与核验/verify_handoff.py')],check=True)
    archive=args.staging_root/(NAME+'.tar.gz')
    with tarfile.open(archive,'w:gz',compresslevel=9) as tar: tar.add(package,arcname=NAME)
    with tarfile.open(archive) as tar:
        members=tar.getmembers(); assert all(m.isdir() or m.isfile() for m in members)
        for row in inventory:
            data=tar.extractfile(NAME+'/'+row['path']).read()
            assert hashlib.sha256(data).hexdigest()==row['sha256']
    digest=sha(archive)
    write(archive.with_suffix(archive.suffix+'.sha256'),digest+'  '+archive.name+'\n')
    summary={'archive':archive.name,'archive_bytes':archive.stat().st_size,'archive_sha256':digest,'package_files':len(inventory)+1,'package_bytes':sum(r['bytes'] for r in inventory)+(package/'04_复现与核验/file_manifest.json').stat().st_size,'figures':12,'archive_member_hashes_verified':len(inventory),'status':'verified'}
    write(args.staging_root/'delivery_verification.json',json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps(summary,ensure_ascii=False,indent=2))

if __name__=='__main__': main()
