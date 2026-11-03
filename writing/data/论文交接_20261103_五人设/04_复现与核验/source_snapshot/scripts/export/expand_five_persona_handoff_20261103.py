#!/usr/bin/env python3
"""Expand the verified compact handoff with experiment-level analyses and evidence."""
from __future__ import annotations
import argparse
import csv
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/analysis'))
from extract_paper_handoff_humanlike_20261103 import CASES

NAME = '论文交接_20261103_五人设'
OLD = ROOT / 'results/reports/paper_handoff_five_personas/a20261103_01'
PERSONAS = ['林若宁', '周远航', '许芳华', '赵明远', '苏晴岚']
TYPES = [('01_仿真', '仿真'), ('02_baseline', 'baseline'), ('03_PatientHub', 'PatientHub'),
         ('04_PTC', 'PTC'), ('05_Emotional_Dynamics', 'Emotional Dynamics'), ('06_IMCS', 'IMCS')]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def csvwrite(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--sim-docs', default='/tmp/paper_handoff_v2_sim_docs', type=Path)
    parser.add_argument('--baseline-docs', default='/tmp/paper_handoff_v2_baseline_docs', type=Path)
    parser.add_argument('--human-docs', default='/tmp/paper_handoff_v2_human_docs', type=Path)
    parser.add_argument('--process', default='/tmp/paper_handoff_v2_process', type=Path)
    parser.add_argument('--extra-sources', action='append', type=Path, default=[])
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    package = args.out / NAME
    previous = OLD / (NAME + '.tar.gz')
    expected = (OLD / (NAME + '.tar.gz.sha256')).read_text().split()[0]
    assert sha(previous) == expected
    with tarfile.open(previous) as archive:
        for member in archive.getmembers():
            relative = Path(member.name)
            assert not relative.is_absolute() and '..' not in relative.parts
            assert relative.parts[0] == NAME
            target = args.out / relative
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                assert member.isfile()
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.extractfile(member).read())
    audit = package / '04_复现与核验'
    parent = audit / 'parent_a20261103_01'
    parent.mkdir()
    for filename in ['analysis_manifest.json', 'file_manifest.json', 'source_selection.csv']:
        shutil.copy2(audit / filename, parent / filename)
    shutil.copy2(package / 'README.md', parent / '原版README.md')
    shutil.copy2(audit / 'verify_handoff.py', audit / 'verify_summary.py')
    added = []

    def copy(source, relative):
        target = package / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        added.append({'package_path': str(relative), 'source_path': str(source),
                      'sha256': sha(source), 'bytes': source.stat().st_size})

    for source_dir, relative in [(args.sim_docs, '05_逐实验分析/01_仿真'),
                                 (args.baseline_docs, '05_逐实验分析/02_baseline'),
                                 (args.human_docs, '05_逐实验分析')]:
        assert source_dir.is_dir(), source_dir
        for path in sorted(source_dir.rglob('*.md')):
            copy(path, Path(relative) / path.relative_to(source_dir))
    for path in sorted(args.process.iterdir()):
        if path.is_file():
            copy(path, Path('02_数据表/process') / path.name)
    examples = args.human_docs / 'evaluation_worked_examples.json'
    if examples.is_file():
        copy(examples, Path('02_数据表/process/evaluation_worked_examples.json'))

    sources = set()
    def select(relative, required=True):
        source = ROOT / relative
        if required:
            assert source.is_file(), source
        if source.is_file():
            sources.add(source)

    for batch, persona, study, analysis, imcs_analysis, baseline, imcs_study in CASES:
        formal = Path('results/humanlike/formal_baseline') / study
        imcs = Path('results/humanlike/therapy_process') / imcs_study
        for suffix in ['patienthub/rubric.json', 'patienthub/judge_metadata.json', 'patienthub/manifest.json',
                       'patienthub/code/patienthub_eval.py', 'ptc_valence/config.json',
                       'ptc_valence/judge_metadata.json', 'ptc_valence/reference_sampling.json',
                       'ptc_valence/manifest.json', 'ptc_valence/private/protocol.py',
                       'ptc_valence/private/analysis.py']:
            select(formal / suffix)
        for suffix in ['protocols/coding.v1_1.zh.txt', 'protocols/coding.v1_1.schema.json',
                       'protocols/narrative.v1_1.zh.txt', 'protocols/narrative.v1_1.schema.json',
                       'judge_identity.json', 'segmentation.json', 'source_audit.json']:
            select(imcs / suffix)
        if batch == '0929':
            report = Path(analysis).parent
            select(report / 'FORMAL_5_REPEAT_FREEZE_PLAN.md')
            select(Path('docs/02_实验分析与评估/类人验证/IMCS_经典版纵向验证/v1.1/02_v1.1全量实验结果.md'))
            select(Path('docs/02_实验分析与评估/类人验证/IMCS_经典版纵向验证/v1.1/04_论文可用性与后续建议.md'))
        else:
            report = Path(str(analysis).replace('results/analysis/', 'results/reports/'))
            imcs_report = Path(str(imcs_analysis).replace('results/analysis/', 'results/reports/'))
            for filename in ['IMCS_V1_1_FULL_REPORT.md', 'IMCS_V1_1_FULL_REPORT_REVIEWED.md',
                             'SEMANTIC_REVIEW.md', 'PROTOCOL_AND_SOURCE_REVIEW.md']:
                select(imcs_report / filename, required=False)
        for filename in ['BASELINE_RUNTIME_REPORT.md', 'HUMANLIKENESS_COMPARISON_REPORT.md',
                         'FOUR_EXPERIMENTS_OVERVIEW.md', 'SEMANTIC_REVIEW.md', 'PROTOCOL_AND_SOURCE_REVIEW.md']:
            select(report / filename, required=filename in ['BASELINE_RUNTIME_REPORT.md', 'HUMANLIKENESS_COMPARISON_REPORT.md'])
    for source_list in args.extra_sources:
        copy(source_list, Path('04_复现与核验/source_recommendations') / (source_list.parent.name + '_' + source_list.name))
        data = json.loads(source_list.read_text())
        if isinstance(data, dict):
            data = data['sources']
        for entry in data:
            if isinstance(entry, dict) and entry.get('copy') is False:
                continue
            if isinstance(entry, dict) and entry.get('sha256'):
                assert sha(ROOT / entry['source']) == entry['sha256'], entry['source']
            select(Path(entry if isinstance(entry, str) else entry['source']))
    for source in sorted(sources):
        assert source.stat().st_size < 1_500_000, ('Unexpected bulk attachment', source)
        copy(source, Path('06_方法与原始报告') / source.relative_to(ROOT))
    source_rows = [r for r in added if r['package_path'].startswith('06_')]
    csvwrite(package / '06_方法与原始报告/source_index.csv', source_rows)
    source_intro = '''# 方法与原始报告

这里保留逐实验分析引用的原始方案、冻结提示/评分规则、分词及参考抽样规则、方法配置和已有报告。文件原样复制，路径沿用仓库结构；SHA-256见[source_index.csv](source_index.csv)。已存在的报告与本次重新整理的说明相互补充，不把原报告中的过度解释直接升级成论文结论。

原报告里的服务器绝对路径、旧相对路径及历史引用保持原貌；有些链接需回原仓库才能打开。交接包的主要阅读入口和25份分析卡另行提供有效包内导航。本目录的源码用于检查历史方法，不建议直接执行，也不是完整实验环境。

赵明远正式baseline/类人验证批次中，报告提到的部分语义/来源审阅文件实际缺失；没有补造这些审阅结论。具体缺项和论文影响见赵明远分析卡。全量对话、模型缓存、checkpoint及失败attempt仍保存在原服务器，以避免大量冗余。

## 附件清单

'''
    source_intro += '\n'.join(f'- [{Path(r["source_path"]).name}]({Path(r["package_path"]).relative_to("06_方法与原始报告")}) — `{Path(r["source_path"]).relative_to(ROOT)}`' for r in source_rows)
    write(package / '06_方法与原始报告/README.md', source_intro + '\n')

    coverage = []
    matrix = ['| 人设 / 存档 | 仿真 | baseline | PatientHub | PTC | Emotion | IMCS |',
              '| --- | --- | --- | --- | --- | --- | --- |']
    for persona, batch in zip(PERSONAS, ['0929', '1024', '1025', '1101', '1101']):
        links = []
        for directory, kind in TYPES:
            matches = list((package / '05_逐实验分析' / directory).glob(f'*{persona}*.md'))
            if persona == '苏晴岚' and kind != '仿真':
                assert not matches
                links.append('待补')
                continue
            assert len(matches) == 1, (persona, kind, matches)
            path = matches[0]
            coverage.append({'persona': persona, 'batch': batch, 'experiment': kind,
                             'document': str(path.relative_to(package)),
                             'characters': len(path.read_text()),
                             'sections': ' / '.join(line.lstrip('# ') for line in path.read_text().splitlines() if line.startswith('## ')),
                             'analysis_scope': '研究问题、输入与协议、处理步骤、统计口径、真实计算示例、结果、局限与回源'})
            links.append(f'[{kind}]({path.relative_to(package)})')
        matrix.append(f'| {persona} / {batch} | ' + ' | '.join(links) + ' |')
    assert len(coverage) == 25
    csvwrite(audit / 'experiment_document_coverage.csv', coverage)
    intro = '''# 五个人设论文交接：逐实验详解版

**先打开[开始阅读.html](开始阅读.html)，按人设与实验类型进入分析说明；浏览图请打开[图册.html](图册.html)。** 两个页面均可在本地离线打开，不依赖网站或模型服务。整理日期：2026-11-03，分析版本：a20261103_02。

本版补齐旧版“跨人设汇总有余、逐实验过程不足”的问题：新增 **25份逐实验分析**（5份仿真、4份baseline、16份验证）及共同方法说明、会谈级中间证据、原始方法和报告。原12张PNG/矢量PDF、快照/run级汇总数据继续保留；图表与旧表未改写。没有重新运行仿真、量表或API评测。

## 按实验阅读

'''
    intro += '\n'.join(matrix)
    intro += '''

每份说明包含研究问题、真实输入和身份、实验设置、数据处理和统计过程、计算例子、结果及解释、异常与限制、回源入口；共同流程集中说明，个案卡保留各自实际分母和结果。

## 目录与使用顺序

```text
开始阅读.html            逐实验阅读导航与渲染版
图册.html                12张论文图预览
00_导读/                 研究设计、论文主张与图注
01_论文图表/             12张PNG + 12张矢量PDF
02_数据表/               仿真、baseline和验证结果；process/是新增中间层
03_关键证据/             冻结协议、身份、完成与恢复凭证
04_复现与核验/           文件hash、来源、离线数值复算和25项文档覆盖表
05_逐实验分析/           5仿真 + 4baseline + 16验证，以及共同分析流程
06_方法与原始报告/       精选原始方法、评分规则、历史结果报告
```

写方法章节先读各类共同流程和相应人设卡；写结果章节使用卡内结果表及`01_论文图表`；复核数值查`02_数据表`。`06_方法与原始报告`用于进一步确认原始规则和历史报告，保留原文件语义及hash。[核验说明](04_复现与核验/README.md)说明如何在离线机器检查。

## 数据层次与样本量

- 仿真：5人设×8条件×5run=200个生成run；2800个快照×量表单元。长量表每快照K=10，短量表K=5，均为测量重复。
- baseline：4人设×5方法×5run=100个生成run、1200场会谈；过程完成与疗程完成分别记录。
- PatientHub：160个被评价run，1920场会谈×9维度=17280条评分记录；NA/error保留，均值只纳入有效项。
- PTC/Emotion：相同候选集合，≥8患者turn者纳入；新增1661场合成会谈情绪指标和固定真人参考指标，参考分段不是独立患者。
- IMCS：120个被评价run、1440场会谈；包含G1及五种baseline，按会谈→run→条件逐级汇总。

**各验证重复使用既有生成run，不能把上面的评价数量相加。** 苏晴岚baseline及验证尚未开展；保留待补，未插值。赵明远IMCS固定语义复核为0/18；不能写成全部人设均经人工语义验证。其他重要异常见相应卡。

## 论文可用范围与后续补充

量表变化、角色一致性、情绪参考距离、互动风格、治疗过程编码是不同构念；各自报告，不合成“类人总分”。各条件n=5，跨人设存在批次与服务环境差异，不宣称临床疗效或总体排名。更多主张对应证据见[写作边界](00_导读/02_主张证据与写作边界.md)。

后续补苏晴岚时应冻结新的baseline/验证manifest，保留模型配置、5个重复及实际完成状态，再依同样层级添加表格与分析卡。建议优先补赵明远缺失的语义/来源审阅和跨人设一致的专家复核；本次仅提出待办，没有代为运行新实验。

本版增加的是方法和分析证据，仍不携带大型checkpoint、全量会谈/请求缓存、模型权重、重复旧图库。真实文本评分例子与冻结规则见分析卡及其附件；如要重跑历史Judge或续跑实验，仍需原仓库和原存档。旧版a20261103_01完整保留，本版来源链见`04_复现与核验/parent_a20261103_01/`。
'''
    write(package / 'README.md', intro)
    # The root README is the canonical index; avoid a second divergent experiment matrix.
    write(package / '05_逐实验分析/README.md', '# 逐实验分析\n\n完整的25项入口见[总目录](../README.md)。各子目录中的共同流程说明请与个案卡一起阅读。\n')
    write(audit / 'README.md', '''# 离线核验与分析过程复查

在交接目录执行：

```sh
python 04_复现与核验/verify_handoff.py
```

只需Python 3.10或更新版本的标准库。先核对包内文件SHA-256，再从快照表重算80行终点统计、从会谈表复算PatientHub与IMCS的run值及情绪动态run均值，检查1200场baseline身份/回合数、25项实验文档覆盖和阅读链接。不会连接模型服务。

`source_selection.csv`是旧版复制来源，`added_source_selection.csv`是本版新增来源；两者是来源映射而非完整文件清单。完整内容以`file_manifest.json`为准。`parent_a20261103_01/`保留旧版身份，`analysis_manifest.json`记录本版及父压缩包hash。

`02_数据表/process/README.md`解释新增字段；分析卡给出数值推导示例。提取程序需要服务器原文件；包内核验程序和已生成表图可离线使用。历史原始报告保留原链接，当前25份分析卡与开始阅读页的本地链接另行验证。

绘图仍使用旧版源码快照及其冻结数据；本版未重新作图。精简原因：逐run图库与重复图型不增信息；临床/因果排名不受本设计支持；苏晴岚缺失验证没有真实输入。详见图表索引。
''')
    copy(ROOT / 'scripts/audit/verify_detailed_handoff_20261103.py', Path('04_复现与核验/verify_handoff.py'))
    for relative in ['scripts/analysis/export_handoff_process_evidence_20261103.py',
                     'scripts/export/expand_five_persona_handoff_20261103.py']:
        copy(ROOT / relative, Path('04_复现与核验/source_snapshot') / relative)

    css = '''body{font-family:system-ui,"Noto Sans CJK SC",sans-serif;max-width:1120px;margin:32px auto;padding:0 24px;color:#233449;line-height:1.8}h1,h2,h3{line-height:1.35}h2{border-bottom:1px solid #dde5ec;padding-bottom:9px;margin-top:40px}a{color:#16638a}table{border-collapse:collapse;display:block;overflow:auto;font-size:14px;margin:20px 0}th,td{border:1px solid #d4dfe7;padding:9px 12px;min-width:72px}th{background:#eef4f8}tr:nth-child(even){background:#f8fafc}pre{background:#eff3f7;padding:18px;overflow:auto}code{font-family:monospace}blockquote{border-left:4px solid #e4b66b;margin-left:0;padding-left:20px;color:#604a2b}img{max-width:100%}nav{padding-bottom:16px;border-bottom:1px solid #d4dfe7}p{overflow-wrap:anywhere}'''
    renderer = MarkdownIt('default', {'html': False})
    documents = [package / 'README.md', audit / 'README.md', package / '02_数据表/process/README.md',
                 *sorted((package / '00_导读').glob('*.md')), *sorted((package / '05_逐实验分析').rglob('*.md'))]
    rendered = {path: (package / '开始阅读.html' if path == package / 'README.md' else path.with_suffix('.html')) for path in documents}
    for path, target in rendered.items():
        body = renderer.render(path.read_text(encoding='utf-8'))
        def replace_link(match):
            url = html.unescape(match.group(1)); parsed = urlsplit(url)
            if parsed.scheme or parsed.netloc:
                return match.group(0)
            resolved = (path.parent / unquote(parsed.path)).resolve()
            if resolved in rendered:
                value = os.path.relpath(rendered[resolved], target.parent)
                if parsed.fragment:
                    value += '#' + parsed.fragment
                return 'href="' + html.escape(value, quote=True) + '"'
            return match.group(0)
        body = re.sub(r'href="([^"]+)"', replace_link, body)
        back = os.path.relpath(package / '开始阅读.html', target.parent)
        md = os.path.relpath(path, target.parent)
        title = path.read_text().splitlines()[0].lstrip('# ')
        write(target, f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title><style>{css}</style></head><body><nav><a href="{back}">实验导航</a> · <a href="{md}">Markdown原文</a></nav>{body}</body></html>')

    csvwrite(audit / 'added_source_selection.csv', added)
    old_inventory = json.loads((parent / 'file_manifest.json').read_text())
    unchanged = [row for row in old_inventory if row['path'].startswith(('01_论文图表/', '02_数据表/'))]
    assert all(sha(package / row['path']) == row['sha256'] for row in unchanged)
    write(audit / 'analysis_manifest.json', json.dumps({
        'analysis_id': 'a20261103_02', 'study': 'paper_handoff_five_personas',
        'intended_output_root': 'results/reports/paper_handoff_five_personas/a20261103_02',
        'date_timezone': '2026-11-03 Asia/Shanghai', 'parent_archive': str(previous.relative_to(ROOT)),
        'parent_archive_sha256': expected, 'command': sys.argv, 'experiment_documents': 25,
        'unchanged_parent_figures_and_tables': len(unchanged), 'original_source_attachments': len(source_rows),
        'new_api_calls': 0, 'new_simulations': 0, 'archive_is_resume_image': False,
        'process_evidence_verification': json.loads((args.process / 'verification.json').read_text())}, ensure_ascii=False, indent=2))
    inventory = [{'path': str(p.relative_to(package)), 'bytes': p.stat().st_size, 'sha256': sha(p)}
                 for p in sorted(package.rglob('*')) if p.is_file() and p != audit / 'file_manifest.json']
    write(audit / 'file_manifest.json', json.dumps(inventory, ensure_ascii=False, indent=2))
    verification = subprocess.check_output([sys.executable, str(audit / 'verify_handoff.py')], text=True)
    print(verification)
    archive_path = args.out / (NAME + '.tar.gz')
    with tarfile.open(archive_path, 'w:gz', compresslevel=9) as archive:
        archive.add(package, arcname=NAME)
    with tarfile.open(archive_path) as archive:
        for row in inventory:
            assert hashlib.sha256(archive.extractfile(NAME + '/' + row['path']).read()).hexdigest() == row['sha256']
    digest = sha(archive_path)
    write(args.out / (archive_path.name + '.sha256'), digest + '  ' + archive_path.name + '\n')
    result = {'status': 'verified', 'archive': archive_path.name, 'archive_bytes': archive_path.stat().st_size,
              'archive_sha256': digest, 'package_files': len(inventory) + 1,
              'experiment_documents': 25, 'original_source_attachments': len(source_rows),
              'unchanged_figures_and_tables': len(unchanged), 'verification': verification.strip().splitlines()}
    write(args.out / 'delivery_verification.json', json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
