"""Fixed Chinese words, original offsets, mutually exclusive coverage; no API calls."""
from collections import Counter
import importlib.metadata
from pathlib import Path
import re
import sys
import unicodedata
from humanlike_validation.deepseek_judge import sha
from .protocol import TYPES

DEPENDENCIES=Path('/tmp/imcs_deps_20261019')
if DEPENDENCIES.exists() and str(DEPENDENCIES) not in sys.path:sys.path.insert(0,str(DEPENDENCIES))


def segmenter():
    import jieba
    jieba.setLogLevel(40)
    tok=jieba.Tokenizer()
    tok.tmp_dir='/tmp'
    return tok


def segmentation_identity():
    import jieba
    p=Path(jieba.__file__)
    return {'name':'jieba','version':importlib.metadata.version('jieba'),'HMM':False,'mode':'default precise',
            'dictionary_sha256':sha(p.with_name('dict.txt')),'implementation_sha256':sha(p),
            'word_inclusion':'any Unicode letter/number; punctuation/whitespace-only tokens excluded',
            'word_boundary_coverage':'token midpoint in original message codepoints; no segmentation of extracted snippets',
            'character_sensitivity':'all non-whitespace Unicode codepoints including punctuation; same exclusive spans',
            'offsets':'Python Unicode codepoints, end exclusive; never UTF-8 byte offsets'}


def tokens(text,tok):
    return [(word,a,b) for word,a,b in tok.tokenize(text,HMM=False) if any(unicodedata.category(c)[0] in 'LN' for c in word)]


def coverage(session,result,tok=None,sensitivity='primary'):
    """Returns word/char coverage after original hierarchy. A/R conflicts are unresolved."""
    tok=tok or segmenter();messages={m['message_id']:m for m in session['messages']}
    ranks={'Action':0,'Reflection':0,'Protest':1,'Performing Change':2,'Reconceptualization':3}
    labels={mid:[None]*len(m['content']) for mid,m in messages.items()}
    warnings=[];eligible=[]
    for e in result.get('events',[]):
        if not e['formal_eligible']:continue
        if sensitivity=='patient_processed' and e['patient_processing']=='brief_acceptance':continue
        if sensitivity=='exact_ranges' and any(s['match']['status'] not in ('exact','exact_offset','normalized') for s in e['located_segments']):continue
        eligible.append(e)
        key=e['main_type']+(' '+e['subtype'] if e['subtype'] else '')
        for seg in e['located_segments']:
            mid=seg['message_id'];a,b=seg['match']['start'],seg['match']['end']
            if sensitivity=='patient_only' and messages[mid]['role']!='patient':continue
            for pos in range(a,b):
                old=labels[mid][pos]
                item=(ranks[e['main_type']],key,e['event_id'])
                if old is None or item[0]>old[0]:labels[mid][pos]=item
                elif item[0]==old[0] and item[1]!=old[1]:
                    labels[mid][pos]=(item[0],'AMBIGUOUS',None)
                    warnings.append('equal_priority_overlap')
    word_counts=Counter();char_counts=Counter();patient_word_counts=Counter();doctor_word_counts=Counter();effective=Counter()
    total_words=0;patient_words=0;total_chars=0
    for mid,m in messages.items():
        for word,a,b in tokens(m['content'],tok):
            total_words+=1;patient_words+=m['role']=='patient'
            cell=labels[mid][(a+b-1)//2]
            if cell and cell[1]!='AMBIGUOUS':
                word_counts[cell[1]]+=1
                (patient_word_counts if m['role']=='patient' else doctor_word_counts)[cell[1]]+=1
        for pos,c in enumerate(m['content']):
            if c.isspace():continue
            total_chars+=1;cell=labels[mid][pos]
            if cell and cell[1]!='AMBIGUOUS':char_counts[cell[1]]+=1;effective[cell[2]]+=1
    def flatten(counter):
        d=dict(counter)
        for main in TYPES:d[main]=sum(v for k,v in counter.items() if k==main or k.startswith(main+' '))
        d['overall']=sum(counter.values());d['high_order']=d['Reconceptualization']+d['Performing Change']
        return d
    wc=flatten(word_counts);cc=flatten(char_counts)
    counts=Counter(e['main_type'] for e in eligible if effective[e['event_id']])
    for e in eligible:
        if effective[e['event_id']] and e['subtype']:counts[e['main_type']+' '+e['subtype']]+=1
    source=Counter(e['emergence'] for e in eligible if effective[e['event_id']])
    return {'total_words':total_words,'patient_words':patient_words,'total_chars':total_chars,
            'word_counts':wc,'char_counts':cc,'patient_word_counts':flatten(patient_word_counts),'doctor_word_counts':flatten(doctor_word_counts),
            'salience':{k:100*v/total_words if total_words else None for k,v in wc.items()},
            'character_salience':{k:100*v/total_chars if total_chars else None for k,v in cc.items()},
            'event_counts':dict(counts),'emergence_counts':dict(source),'effective_event_ids':sorted(k for k,v in effective.items() if v),
            'overlap_warning_codepoints':len(warnings),'formal_events':sum(source.values()),
            'candidates_or_unranged':sum(not e['formal_eligible'] for e in result.get('events',[])),
            'doctor_included_word_share':100*sum(doctor_word_counts.values())/sum(word_counts.values()) if word_counts else None}
