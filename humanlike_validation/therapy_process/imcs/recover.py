"""Zero-API recovery of omitted nullable offsets; never edit wire data or labels."""
from copy import deepcopy
import json
from pathlib import Path
from humanlike_validation.deepseek_judge import read,save,sha
from .study import DEFAULT,verify
from .protocol import validate_raw


def add_nullable_offsets(raw):
    normalized=deepcopy(raw)
    data=json.loads(normalized['choices'][0]['message']['content'])
    changes=[]
    for event in data.get('events',[]):
        for index,segment in enumerate(event.get('segments',[])):
            for key in ('start','end'):
                if key not in segment:
                    segment[key]=None
                    changes.append({'event':event['local_id'],'segment':index,'field':key,'value':None})
    normalized['choices'][0]['message']['content']=json.dumps(data,ensure_ascii=False)
    return normalized,changes


def recover(output=DEFAULT):
    output=Path(output);verify(output);dest=output/'recovery01'
    if dest.exists():raise FileExistsError('preserve recovery receipts; inspect existing recovery instead')
    overrides={};base_hashes={str(p.relative_to(output)):sha(p) for p in (output/'cache').glob('*/*.json')}
    for path in sorted((output/'cache').glob('*_S*/result.json')):
        if read(path)['status']=='ok':continue
        task=read(output/'coding_tasks'/f'{path.parent.name}.json')
        attempts=sorted(path.parent.glob('attempt_*.json'))
        # Last original attempt, independent of score/event counts; never choose the better labels.
        source=attempts[-1];attempt=read(source)
        if not attempt.get('response'):raise ValueError('no completed response to recover')
        normalized,changes=add_nullable_offsets(attempt['response'])
        if not changes:raise ValueError('failure is not omitted nullable offset metadata')
        checked=validate_raw(normalized,task)
        if checked['status']!='ok':raise ValueError('original validator still rejects normalized response: '+str(checked))
        target=dest/path.parent.name
        save(target/'normalized_response.json',normalized)
        save(target/'result.json',{'input_sha256':task['input_sha256'],**checked})
        overrides[task['id']]={'result_path':str((target/'result.json').relative_to(output)),
            'normalized_response_path':str((target/'normalized_response.json').relative_to(output)),
            'original_attempt':str(source.relative_to(output)),'original_attempt_sha256':sha(source),
            'changes':changes,'normalization_only':True,'api_calls':0}
    for name,h in base_hashes.items():
        if sha(output/name)!=h:raise ValueError('original cache changed')
    receipt={'api_calls':0,'additional_cost_cny':0,'recovered_sessions':len(overrides),'overrides':overrides,
             'original_cache_hashes':base_hashes,'original_manifest_sha256':sha(output/'manifest.json'),
             'protocol_changed':False,'labels_quotes_or_rationales_changed':False,
             'policy':'append missing start/end=null only; choose last original attempt, then original validator resolves quotes'}
    save(dest/'recovery_manifest.json',receipt)
    return {'api_calls':0,'additional_cost_cny':0,'recovered_sessions':len(overrides)}


if __name__=='__main__':print(recover())
