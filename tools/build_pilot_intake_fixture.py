#!/usr/bin/env python3
"""Deterministic construction of a 12-dyad dry run. Never human evidence."""
import copy,json,hashlib
from pathlib import Path
from pilot_intake import ROOT,digest,load

def write_json(path,obj):
    path.write_text(json.dumps(obj,indent=2)+'\n')

def build(out):
    out=Path(out); out.mkdir(parents=True,exist_ok=True); raw=out/'raw_constructed'; raw.mkdir(exist_ok=True)
    roster=ROOT/'fixtures/constructed_roster_12.json'; alloc=ROOT/'fixtures/constructed_pilot_allocation.json'; assignments=load(alloc)['assignments']; bank=load(ROOT/'tasks/TASK_BANK_MANIFEST.json')
    r={'schema_version':'P14-WORK/0.1','record_kind':'constructed_test','record_id':'DRYRUN_CAPTURE','time_unit':'ms',**{k:[] for k in ('actors','dyads','tasks','versions','intervals','acceptance_decisions','capture_gaps','latencies','evidence_sources')}}
    phases=[]; grades=[]; adjudications=[]; roles={role:'DEMO_STAFF_'+role for role in ('coder1','coder2','adjudicator','grader1','grader2','grade_adjudicator')}; M=60000
    def source(sid,text,kind):
        f=raw/(sid+'.txt'); f.write_text(text+'\n'); r['evidence_sources'].append({'source_id':sid,'sha256':digest(f),'relative_path':f.name,'kind':'constructed_'+kind}); return digest(f)
    for j,ass in enumerate(assignments):
        dyad=ass['unit_id']; prod=dyad+'_P'; rev=dyad+'_R'; r['actors']+= [{'actor_id':prod,'role':'producer'},{'actor_id':rev,'role':'reviewer'}]; r['dyads'].append({'dyad_id':dyad,'arm':ass['arm'],'actor_ids':[prod,rev]})
        for k,form in enumerate(bank['orders'][ass['order_id']-1]):
            t=f'{dyad}_T{k+1}'; start=(j*4+k)*50*M; deadline=start+45*M; kind=(j+k)%4
            # 0: first-pass accept; 1: revised accept; 2: revised reject; 3: timeout.
            if kind==0: sequence=[('draft',12),('review',6),('closeout',2)]
            elif kind==3: sequence=[('draft',20),('review',10),('correction',10),('closeout',5)]
            else: sequence=[('draft',12+j%3),('review',6),('correction',4+k%2),('closeout',2)]
            end=start; ph=[]
            for name,mins in sequence:
                ph.append({'phase':name,'start_ms':end,'end_ms':end+mins*M}); end+=mins*M
            accepted=kind in (0,1); status='accepted' if accepted else ('timed_out' if kind==3 else 'rejected')
            v=t+'_V2' if kind else t+'_V1'; v0=t+'_V1'; evid=t+'_LOG'; grade1=t+'_G1'; grade2=t+'_G2'; grading='constructed grading labels (not actual work or graders)'
            source(evid,'Constructed timing, phase, and decision fixture '+t,'timeline')
            source(grade1,grading+' '+t+' rater1','grading'); source(grade2,grading+' '+t+' rater2','grading')
            h0=source(v0,'CONSTRUCTED TEST ARTIFACT ONLY '+t+' first version','artifact'); r['versions'].append({'version_id':v0,'task_id':t,'parent_ids':[],'sha256':h0,'aic_reference':None})
            h=h0
            if kind:
                h=source(v,'CONSTRUCTED TEST ARTIFACT ONLY '+t+' second version','artifact'); r['versions'].append({'version_id':v,'task_id':t,'parent_ids':[v0],'sha256':h,'aic_reference':None})
            final_dec=t+'_FINAL' if kind!=3 else None
            if kind:
                r['acceptance_decisions'].append({'decision_id':t+'_REVISION','task_id':t,'version_id':v0,'reviewer_id':rev,'at_ms':ph[1]['end_ms'],'decision':'revise','criteria_pass':False,'required_closeout_complete':False,'rubric_id':'P14-RUBRIC/1.0','evidence_refs':[evid]})
            if final_dec:
                r['acceptance_decisions'].append({'decision_id':final_dec,'task_id':t,'version_id':v,'reviewer_id':rev,'at_ms':end,'decision':'accept' if accepted else 'reject','criteria_pass':accepted,'required_closeout_complete':True,'rubric_id':'P14-RUBRIC/1.0','evidence_refs':[evid]})
            quality=kind!=2
            r['tasks'].append({'task_id':t,'dyad_id':dyad,'family':next(x['family'] for x in bank['tasks'] if x['id']==form),'form_id':form,'start_ms':start,'deadline_ms':deadline,'closure_ms':end,'terminal_status':status,'final_version_id':v,'final_decision_id':final_dec,'quality_pass':quality,'quality_evidence_ref':grade1,'capture_complete':True,'terminal_evidence_refs':[evid],'contribution_id':t+'_C'})
            phases.append({'task_id':t,'phases':ph,'evidence_refs':[evid]})
            for n,p in enumerate(ph):
                phase=p['phase']; duration=p['end_ms']-p['start_ms']
                for actor,role in ((prod,'producer'),(rev,'reviewer')):
                    stage={'draft':('D',None),'review':(None,'V'),'correction':('R','VR'),'closeout':('H','O')}[phase][role=='reviewer']
                    state='active' if stage else 'required_availability'
                    r['intervals'].append({'interval_id':f'{t}_{role}_{n}','actor_id':actor,'dyad_id':dyad,'start_ms':p['start_ms'],'end_ms':p['end_ms'],'scope':'operational','effort_state':state,'stage':stage,'allocation_status':'task_resolved','allocations':[{'task_id':t,'allocated_ms':duration}],'version_ids':[v0 if phase in ('draft','review') else v],'evidence_refs':[evid]})
            key=load(ROOT/'tasks/research_reference'/f'{form}_KEY.json'); items=key['critical_rules']+['source:'+x for x in key['required_source_ids']]
            a={x:True for x in items}; a[items[0]]=quality; b=dict(a); adj={}
            if k==0 and j%3==0:
                b[items[-1]]=False
                adj[items[-1]]={'pass':a[items[-1]],'reason':'Constructed disagreement resolution to test branch','adjudicator_id':roles['grade_adjudicator'],'evidence_refs':[grade1,grade2]}
            grades.append({'task_id':t,'endpoint_sha256':h,'missing_reason':None,'grader1':a,'grader2':b,'adjudicated':adj,'ordinal_scores':{'grader1':{'clarity':3,'organization':3,'actionability':3},'grader2':{'clarity':3,'organization':4,'actionability':3}},'grading_evidence_refs':{'grader1':[grade1],'grader2':[grade2]}})
    records={n:copy.deepcopy(r) for n in ('capture','coder1','coder2','reference')}
    for n,rr in records.items(): rr['record_id']='DRYRUN_'+n.upper()
    # Two coding discrepancies (no artificial human data): same total, different activity labels.
    for t in [r['tasks'][0]['task_id'],r['tasks'][7]['task_id']]:
        i=next(i for i in records['coder2']['intervals'] if i['allocations'][0]['task_id']==t and i['stage']=='V'); i['stage']='VR'
        adjudications.append({'task_id':t,'adjudicator_id':roles['adjudicator'],'reason':'Constructed V/VR difference resolved to coder1; software branch test','evidence_refs':[t+'_LOG']})
    bundle={'schema_version':'P14-PILOT-INTAKE/1.0','record_kind':'constructed_test','packet_hashes':{f"{t['id']}.{ext}":digest(ROOT/'tasks/participant_packets'/f"{t['id']}.{ext}") for t in bank['tasks'] for ext in ('json','md')},'rubric_sha256':digest(ROOT/'protocol/ACCEPTANCE_AND_QUALITY_RUBRIC.md'),'roles':roles,'records':records,'phase_logs':phases,'timing_adjudications':adjudications,'grades':grades}
    write_json(out/'CONSTRUCTED_PILOT_BUNDLE.json',bundle); return bundle

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output-dir',type=Path,required=True); args=p.parse_args(); build(args.output_dir)
