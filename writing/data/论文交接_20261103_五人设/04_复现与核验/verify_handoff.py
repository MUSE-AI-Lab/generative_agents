#!/usr/bin/env python3
"""Portable verification of the detailed handoff; no models or external services."""
import csv
import json
import math
import runpy
import statistics
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
runpy.run_path(str(ROOT / '04_复现与核验/verify_summary.py'))


def read(relative):
    with (ROOT / relative).open(encoding='utf-8-sig') as stream:
        return list(csv.DictReader(stream))


def equal(a, b):
    assert math.isclose(float(a), float(b), abs_tol=1e-9), (a, b)


process = '02_数据表/process/'
human = '02_数据表/humanlike/'
hub = read(process + 'patienthub_session.csv')
assert len(hub) == 17280
grouped = defaultdict(list)
for row in hub:
    grouped[tuple(row[k] for k in ['persona', 'group', 'outer_run', 'aspect'])].append(row)
for row in read(human + 'patienthub_run.csv'):
    sessions = grouped[tuple(row[k] for k in ['persona', 'group', 'outer_run', 'aspect'])]
    assert len(sessions) == int(row['n_sessions']) == 12
    for status, key in [('ok', 'n_ok'), ('NA', 'n_na'), ('error', 'n_error')]:
        assert sum(x['status'].lower() == status.lower() for x in sessions) == int(row[key])
    scores = [float(x['score']) for x in sessions if x['status'] == 'ok']
    if scores:
        equal(statistics.mean(scores), row['score_mean'])
    else:
        assert not row['score_mean']

baseline = read(process + 'baseline_session.csv')
assert len(baseline) == len({(r['persona'], r['meeting_id']) for r in baseline}) == 1200
for row in read(human + 'baseline_runs.csv'):
    sessions = [r for r in baseline if r['persona'] == row['persona'] and r['run_id'] == row['run_id']]
    assert len(sessions) == int(row['sessions']) == 12
    assert sorted(int(r['ordinal']) for r in sessions) == list(range(1, 13))
    for key in ['patient_turns', 'doctor_turns', 'unknown_cost_calls']:
        equal(sum(int(r[key]) for r in sessions), row[key])

imcs = read(process + 'imcs_session.csv')
assert len(imcs) == 1440
for row in imcs:
    equal(100 * float(row['overall_im_words']) / float(row['total_words']), row['overall_salience'])
    equal(100 * float(row['high_order_im_words']) / float(row['total_words']), row['high_order_salience'])
for row in read(human + 'imcs_runs.csv'):
    sessions = [r for r in imcs if r['persona'] == row['persona'] and r['run_alias'] == row['run_alias']]
    assert len(sessions) == 12
    equal(statistics.mean(float(r['overall_salience']) for r in sessions), row['primary'])
    equal(statistics.mean(float(r['high_order_salience']) for r in sessions), row['complete__high_order'])
    for phase in ['early', 'middle', 'late']:
        selected = [r for r in sessions if r['phase'] == phase]
        assert len(selected) == 4
        equal(statistics.mean(float(r['overall_salience']) for r in selected), row['phase_' + phase])

emotion = read(process + 'emotional_session.csv')
assert len(emotion) == 1661
keys = ['transition_rate', 'entropy_bits', 'delta_positive', 'delta_negative', 'negative_streak_fraction']
emotion_runs = 0
for row in read(human + 'run_dynamics.csv'):
    if row['group'] in ['Eeyore', 'HOPE']:
        continue
    sessions = [r for r in emotion if all(r[k] == row[k] for k in ['persona', 'group', 'run'])]
    assert len(sessions) == int(row['sessions'])
    for key in keys:
        equal(statistics.mean(float(r[key]) for r in sessions), row[key])
    emotion_runs += 1
assert emotion_runs == 160
reference = read(process + 'human_reference_session.csv')
assert sum(r['group'] == 'Eeyore' for r in reference) == 266
assert sum(r['group'] == 'HOPE' for r in reference) == 58

examples = json.loads((ROOT / process / 'evaluation_worked_examples.json').read_text())
positions = examples['ptc_position_distributions']
distances = []
for turn in range(1, 9):
    p = next(r['distribution'] for r in positions if r['group'] == 'anna_base' and r['patient_turn'] == turn)
    q = next(r['distribution'] for r in positions if r['group'] == 'Eeyore' and r['patient_turn'] == turn)
    mixture = [(x + y) / 2 for x, y in zip(p, q)]
    kl_p = sum(x * math.log(x / m) for x, m in zip(p, mixture) if x)
    kl_q = sum(x * math.log(x / m) for x, m in zip(q, mixture) if x)
    distances.append(math.sqrt((kl_p + kl_q) / 2))
alignment = next(r for r in read(human + 'alignment_run.csv')
                 if r['persona'] == '许芳华' and r['run'] == 'anna_base_r01'
                 and r['kind'] == 'ptc' and r['reference'] == 'Eeyore')
equal(statistics.mean(distances), alignment['turn1_8_js'])
labels = [r['label'] for r in sorted(examples['ptc_emotion']['labels'], key=lambda r: r['patient_turn'])
          if r['kind'] == 'valence']
assert len(labels) == 20
session = next(r for r in emotion if r['persona'] == '许芳华' and r['session'] == 'N0181')
equal(sum(a != b for a, b in zip(labels, labels[1:])) / 19, session['transition_rate'])
for index, label in enumerate(['positive', 'neutral', 'negative']):
    equal(labels.count(label) / 20, json.loads(session['full'])[index])

coverage = read('04_复现与核验/experiment_document_coverage.csv')
assert len(coverage) == 25
assert len({r['document'] for r in coverage}) == 25
for row in coverage:
    path = ROOT / row['document']
    body = path.read_text(encoding='utf-8')
    assert len(body) >= 2000, path
    assert path.with_suffix('.html').is_file(), path
    assert body.count('\n## ') >= 4, path


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        self.urls.extend(value for key, value in attrs if key in ['href', 'src'] and value)


checked_links = 0
for path in [ROOT / '开始阅读.html', *sorted((ROOT / '05_逐实验分析').rglob('*.html'))]:
    parser = Links()
    parser.feed(path.read_text(encoding='utf-8'))
    for url in parser.urls:
        parsed = urlsplit(url)
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        target = (path.parent / unquote(parsed.path)).resolve()
        assert target.is_relative_to(ROOT.resolve()) and target.exists(), (path, url)
        checked_links += 1

print(json.dumps({'status': 'PASS', 'experiment_documents': 25,
                  'patienthub_session_rows': len(hub), 'baseline_sessions': len(baseline),
                  'imcs_sessions': len(imcs), 'emotional_sessions': len(emotion),
                  'emotional_runs_recomputed': emotion_runs, 'navigation_links_checked': checked_links,
                  'ptc_position_js_and_emotion_label_examples_recomputed': True,
                  'new_model_or_api_calls': 0}, ensure_ascii=False))
