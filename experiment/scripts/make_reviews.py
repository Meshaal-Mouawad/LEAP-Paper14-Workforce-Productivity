from pathlib import Path
import json,sys,hashlib
root=Path(__file__).resolve().parents[1]
read=lambda p:json.loads((root/p).read_text())
mode=sys.argv[1]
assignment=read('private/assignment.json');cases=read('private/cases.json');rules=read('private/rules.json');drafts={}
if mode=='R':
    for i in range(1,5):
        raw=(root/f'returns/P{i}.json').read_bytes()
        assert hashlib.sha256(raw).hexdigest()==read(f'receipts/P{i}_seal.json')['sha256']
        for x in json.loads(raw):
            k=x['case_id'];assert k in assignment[f'P{i}'] and k not in drafts;drafts[k]={f:v for f,v in x.items() if f!='case_id'}
else:
    drafts={k:v['original'] for k,v in read('private/challenges.json').items()}
for batch,ids in assignment.items():
    if not batch.startswith(mode):continue
    obj=dict(rules);obj['directions']="""Review each candidate against its source independently. Use only the supplied material. Work without an external calculator, code, external information or other agents. File I/O is permitted only for this packet and your response. Report a JSON array with one object per case: case_id, decision ('accept' if the draft is fully correct, else 'revise'), flagged_fields (names of wrong fields in the original candidate), and answer (the final eight-field answer, omit case_id there). Supply the full endpoint even when accepting. Do not explain your reasoning."""
    obj['cases']=[{'case':cases[k],'candidate':drafts[k]} for k in ids]
    with (root/f'packets/{batch}.json').open('x') as f:json.dump(obj,f,indent=2,ensure_ascii=False);f.write('\n')
