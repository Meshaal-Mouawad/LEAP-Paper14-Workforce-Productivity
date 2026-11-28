#!/usr/bin/env python3
"""Check P14 task-pilot cohort and capture/reference agreement; never authorize enrollment."""
from __future__ import annotations
import argparse, hashlib, json, math
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np
from reconcile_worklog import reconcile, require, index, ACTIVE
from randomize import allocate

ROOT = Path(__file__).resolve().parents[1]
STAGES = ('D','V','R','VR','H','O','U')
ROLES = ('producer','reviewer')
CAPS = {'draft':20*60000,'review':10*60000,'correction':10*60000,'closeout':5*60000}


def load(p): return json.loads(Path(p).read_text())
def digest(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def check_int(x): return type(x) is int and x >= 0

def summarize(errors):
    if not errors: return {'n':0,'median':None,'p90':None,'max':None}
    return {'n':len(errors),'median':float(np.median(errors)),
            'p90':float(np.quantile(errors,.90,method='linear')),'max':float(max(errors))}

def pilot_intake(bundle, roster_path, allocation_path, evidence_root, aic_paths=(), root=ROOT):
    """Bundle retains full raw-coded versions and grade decisions; all input files hash-verified.
    A successful constructed check is a software result only. The caller must review
    real coder independence, clock synchronization, recording/consent and source content.
    """
    root=Path(root); evidence_root=Path(evidence_root)
    cfg=load(root/'protocol/protocol_config.json'); bank=load(root/'tasks/TASK_BANK_MANIFEST.json')
    roster=load(roster_path); alloc=load(allocation_path)
    require(bundle['schema_version']=='P14-PILOT-INTAKE/1.0','Unexpected intake version')
    require(alloc['kind']=='task_pilot' and alloc['assignment_design']=='complete_balanced_unstratified','Not the fixed task pilot allocation')
    require(alloc['material_kind']==roster['material_kind'] and alloc['roster_sha256']==digest(roster_path),'Roster identity mismatch')
    require(alloc['contains_outcomes'] is False,'Allocation contains outcomes')
    require(alloc['assignments']==allocate(roster['unit_ids'],'task_pilot',alloc['seed']),'Allocation does not reproduce')
    expected=index(alloc['assignments'],'unit_id')
    require(len(expected)==cfg['pilot_dyads_total'],'Wrong pilot cohort size')
    require(Counter(x['arm'] for x in expected.values())=={'ai':6,'human':6},'Wrong allocation balance')
    record_kind={'constructed_roster':'constructed_test','frozen_study_roster':'human_observation'}.get(roster['material_kind'])
    require(record_kind is not None and bundle['record_kind']==record_kind,'Mixed constructed/observed input')
    require(bundle['packet_hashes']=={f"{t['id']}.{ext}":digest(root/'tasks/participant_packets'/f"{t['id']}.{ext}") for t in bank['tasks'] for ext in ('json','md')},'Packet hashes mismatch')
    require(bundle['rubric_sha256']==digest(root/'protocol/ACCEPTANCE_AND_QUALITY_RUBRIC.md'),'Rubric identity mismatch')
    # Explicit metadata records cannot themselves establish genuine independence.
    ids=bundle['roles']; require(set(ids)=={'coder1','coder2','adjudicator','grader1','grader2','grade_adjudicator'},'Reference roles missing')
    require(all(isinstance(v,str) and v.strip() for v in ids.values()),'Missing research staff IDs')
    require(len({ids[x] for x in ('coder1','coder2','adjudicator')})==3 and len({ids[x] for x in ('grader1','grader2','grade_adjudicator')})==3,'Non-independent coder or grader IDs')
    names=('capture','coder1','coder2','reference'); records=bundle['records']; require(set(records)==set(names),'Four record versions required')
    require(len({records[n]['record_id'] for n in names})==4,'Distinct record IDs required')
    phases=index(bundle['phase_logs'],'task_id'); failures=[]; summaries={}; tasks_by={}; actors_by={}; roles_by={}; measure={}; outcomes={};
    families={x['id']:x['family'] for x in bank['tasks']}
    for name in names:
        r=records[name]; require(r['record_kind']==record_kind,'Record kind mismatch')
        if record_kind=='human_observation':
            require(not any(x['kind'].startswith('constructed') for x in r['evidence_sources']),'Known constructed source in observed intake')
        s=reconcile(r,aic_paths=aic_paths,evidence_root=evidence_root); summaries[name]=s
        tasks=index(r['tasks'],'task_id'); dyads=index(r['dyads'],'dyad_id'); actors=index(r['actors'],'actor_id'); roles={a:x['role'] for a,x in actors.items()}
        require(set(dyads)==set(expected),'Missing or extra dyads')
        require(len(tasks)==cfg['pilot_dyads_total']*cfg['tasks_per_dyad'],'Missing or extra tasks')
        require(not set(ids.values()) & {a for d in dyads.values() for a in d['actor_ids']},'Research staff overlaps task workers')
        require(set(phases)==set(tasks),'Missing or extra phase logs')
        for d,assignment in expected.items():
            require(dyads[d]['arm']==assignment['arm'],'Wrong assigned arm')
            tt=sorted((t for t in tasks.values() if t['dyad_id']==d),key=lambda t:t['start_ms'])
            require([t['form_id'] for t in tt]==bank['orders'][assignment['order_id']-1],'Wrong task portfolio/order')
            for t in tt:
                require(t['family']==families[t['form_id']],'Wrong task family')
                require(t['deadline_ms']-t['start_ms']==45*60000,'Task deadline does not match fixed window')
        if name!='capture':
            require(dyads==index(records['capture']['dyads'],'dyad_id'),'Changed dyad membership or assignment')
            for t in tasks.values():
                b=tasks_by['capture'][t['task_id']]
                require(all(t[k]==b[k] for k in ('dyad_id','family','form_id','start_ms','deadline_ms','contribution_id')),'Reference changed task identity/window')
            require(all(roles.get(a)==r0 for a,r0 in roles_by['capture'].items() if r0 in ROLES),'Changed actor roles')
        tasks_by[name]=tasks; roles_by[name]=roles; actors_by[name]=actors
        for d in s['dyads']:
            if not d['capture_complete']: failures.append(f"{name}: incomplete physical capture {d['dyad_id']}")
            if d['U_ms']: failures.append(f"{name}: unresolved active stage {d['dyad_id']}")
            if not d['observed_D_ms'] or not d['observed_L_ms']: failures.append(f"{name}: nonpositive measured production/full labor {d['dyad_id']}")
            if d['unallocated_active_ms']: failures.append(f"{name}: unresolved task allocation {d['dyad_id']}")
        m={t:{role:{k:0 for k in STAGES} for role in ROLES} for t in tasks}
        for i in r['intervals']:
            if i['scope']=='operational' and i['effort_state'] in ACTIVE:
                for a in i['allocations']: m[a['task_id']][roles[i['actor_id']]][i['stage']]+=a['allocated_ms']
        measure[name]=m
        versions=index(r['versions'],'version_id')
        for x in s['task_outcomes']:
            if tasks[x['task_id']]['terminal_status']=='accepted' and not x['A']:
                failures.append(f"{name}: claimed acceptance fails timely closeout/criteria {x['task_id']}")
        outcomes[name]={x['task_id']:{'A':x['A'],'version_sha256':versions[x['final_version_id']]['sha256'] if x['final_version_id'] else None,
                                     'quality_pass':x['quality_pass']} for x in s['task_outcomes']}
    # Phase logs are tied to raw capture evidence. Deviations are recorded, never silently omitted.
    c=records['capture']; source_ids={x['source_id'] for x in c['evidence_sources']}
    decisions=defaultdict(list)
    for x in c['acceptance_decisions']: decisions[x['task_id']].append(x)
    for t,p in phases.items():
        task=tasks_by['capture'][t]; rows=p['phases']; sequence=[r['phase'] for r in rows]
        require(sequence in [['draft','review','closeout'],['draft','review','correction','closeout'],['draft'],['draft','review'],['draft','review','correction']], 'Invalid phase sequence')
        require(bool(p['evidence_refs']) and set(p['evidence_refs'])<=source_ids,'Phase log lacks source reference')
        require(all(check_int(r['start_ms']) and check_int(r['end_ms']) and r['end_ms']>=r['start_ms'] for r in rows),'Invalid phase timestamps')
        deviations=[]
        if rows[0]['start_ms']!=task['start_ms'] or rows[-1]['end_ms']!=min(task['closure_ms'],task['deadline_ms']): deviations.append('phase boundary mismatch')
        if any(a['end_ms']!=b['start_ms'] for a,b in zip(rows,rows[1:])): deviations.append('phase discontinuity')
        if any(r['end_ms']-r['start_ms']>CAPS[r['phase']] for r in rows): deviations.append('phase cap exceeded')
        revs=[x for x in decisions[t] if x['decision']=='revise']
        if len(revs)>1 or ('correction' in sequence)!=bool(revs): deviations.append('correction-cycle mismatch')
        if outcomes['capture'][t]['A'] and sequence[-1]!='closeout': deviations.append('accepted without closeout phase')
        if deviations: failures.extend(f'phase {t}: {x}' for x in deviations)
    # Exact adjudication records for the material aggregate timing/acceptance disagreements.
    disputed={t for t in tasks_by['capture'] if measure['coder1'][t]!=measure['coder2'][t] or outcomes['coder1'][t]!=outcomes['coder2'][t]}
    # Detect differing timing boundaries even when role-stage totals agree. Ignore IDs and evidence pointers.
    def timeline(r,t):
        return sorted((i['actor_id'],i['start_ms'],i['end_ms'],i['scope'],i['effort_state'],i['stage'] or '',a['allocated_ms'])
                      for i in r['intervals'] for a in i['allocations'] if a['task_id']==t)
    disputed |= {t for t in tasks_by['capture'] if timeline(records['coder1'],t)!=timeline(records['coder2'],t)}
    # A reference that changes agreed coding must also have a reason.
    disputed |= {t for t in tasks_by['capture'] if measure['reference'][t]!=measure['coder1'][t] or outcomes['reference'][t]!=outcomes['coder1'][t] or timeline(records['reference'],t)!=timeline(records['coder1'],t)}
    adjud=index(bundle['timing_adjudications'],'task_id'); ref_sources={x['source_id'] for x in records['reference']['evidence_sources']}
    require(set(adjud)==disputed,'Unresolved or extraneous timing/acceptance adjudication')
    for t,x in adjud.items():
        require(x['adjudicator_id']==ids['adjudicator'] and bool(x['reason'].strip()) and bool(x['evidence_refs']) and set(x['evidence_refs'])<=ref_sources,'Incomplete timing adjudication')
    # Timing agreement: numerator is task-level absolute error, reference denominator floor fixed by P3.
    floor=cfg['timing_reference_denominator_floor_ms']; rows=[]
    for t,task in tasks_by['capture'].items():
        cm,rm=measure['capture'][t],measure['reference'][t]
        ct=sum(sum(x.values()) for x in cm.values()); rt=sum(sum(x.values()) for x in rm.values())
        errors={role:{k:abs(cm[role][k]-rm[role][k])/max(rm[role][k],floor) for k in STAGES} for role in ROLES}
        total_err=abs(ct-rt)/max(rt,floor)
        role_errors={role:abs(sum(cm[role].values())-sum(rm[role].values()))/max(sum(rm[role].values()),floor) for role in ROLES}
        stage_errors={k:abs(sum(cm[role][k] for role in ROLES)-sum(rm[role][k] for role in ROLES))/max(sum(rm[role][k] for role in ROLES),floor) for k in STAGES}
        a=outcomes['capture'][t]; b=outcomes['reference'][t]; mismatch=a['A']!=b['A'] or a['version_sha256']!=b['version_sha256']
        if mismatch: failures.append(f'{t}: operational acceptance/version mismatch')
        rows.append({'task_id':t,'arm':expected[task['dyad_id']]['arm'],'capture_active_ms':ct,'reference_active_ms':rt,'absolute_relative_error':total_err,'role_stage_error':errors,'role_error':role_errors,'stage_error':stage_errors,'acceptance_or_version_mismatch':mismatch})
    groups={'pooled':rows,**{a:[r for r in rows if r['arm']==a] for a in ('human','ai')}}
    timing={g:summarize([r['absolute_relative_error'] for r in rr]) for g,rr in groups.items()}
    timing_by_role_stage={g:{role:{k:summarize([r['role_stage_error'][role][k] for r in rr]) for k in STAGES} for role in ROLES} for g,rr in groups.items()}
    if timing['pooled']['median']>cfg['pilot_timing_error_median_max']: failures.append('Pooled median timing error exceeds 5%')
    if timing['pooled']['p90']>cfg['pilot_timing_error_p90_max']: failures.append('Pooled p90 timing error exceeds 10%')
    # Critical-item agreement from the existing grouped task-key criteria plus required citations.
    grades=index(bundle['grades'],'task_id'); require(set(grades)==set(tasks_by['reference']),'Missing/extra endpoint grades')
    agreement=0; nitems=0; unresolved=[]; grade_rows=[]
    for t,g in grades.items():
        key=load(root/'tasks/research_reference'/f"{tasks_by['reference'][t]['form_id']}_KEY.json")
        critical=key['critical_rules']+['source:'+s for s in key['required_source_ids']]
        require(len(set(critical))==len(critical),'Duplicate key criteria')
        require(g['endpoint_sha256']==outcomes['reference'][t]['version_sha256'],'Grading is bound to wrong endpoint')
        if g['endpoint_sha256'] is None:
            require(g['missing_reason'] and g['grader1'] is None and g['grader2'] is None and g['adjudicated']=={},'Missing endpoint requires explicit ungraded record')
            unresolved.append(t); continue
        require(not g.get('missing_reason'),'Present endpoint marked missing')
        for rater in ('grader1','grader2'):
            require(bool(g['grading_evidence_refs'][rater]) and set(g['grading_evidence_refs'][rater])<=ref_sources,'Missing grading source evidence')
            ords=g['ordinal_scores'][rater]; require(set(ords)=={'clarity','organization','actionability'} and all(type(x) is int and 1<=x<=4 for x in ords.values()),'Invalid ordinal scores')
        a,b=g['grader1'],g['grader2']; require(a is not None and b is not None,'Missing critical-item ratings')
        for rating in (a,b): require(set(rating)==set(critical) and all(type(x) is bool for x in rating.values()),'Incorrect critical-item roster/values')
        different={k for k in critical if a[k]!=b[k]}; agreement+=len(critical)-len(different); nitems+=len(critical)
        require(set(g['adjudicated'])==different,'Critical disagreement unresolved or extraneous adjudication')
        resolved=dict(a)
        for k,x in g['adjudicated'].items():
            require(type(x['pass']) is bool and x['reason'].strip() and x['adjudicator_id']==ids['grade_adjudicator'],'Invalid grade adjudication')
            require(bool(x['evidence_refs']) and set(x['evidence_refs'])<=ref_sources,'Grade adjudication lacks source reference')
            resolved[k]=x['pass']
        q=all(resolved.values()); require(outcomes['reference'][t]['quality_pass'] is q,'Reference critical-pass flag disagrees with grades')
        grade_rows.append({'task_id':t,'critical_items':len(critical),'agreements':len(critical)-len(different),'resolved_quality_pass':q,'ordinal_scores':g['ordinal_scores']})
    agree=agreement/nitems if nitems else None
    if agree is None or agree<cfg['pilot_critical_item_raw_agreement_min']: failures.append('Raw critical-item agreement below 90% or unavailable')
    if unresolved: failures.append('Missing endpoint grades: '+', '.join(unresolved))
    return {'schema_version':'P14-PILOT-INTAKE-RESULT/1.0','record_kind':record_kind,'cohort_dyads':len(expected),'cohort_tasks':len(rows),
            'record_versions_verified':len(names),'record_hashes':{n:hashlib.sha256(json.dumps(records[n],sort_keys=True,separators=(',',':')).encode()).hexdigest() for n in names},
            'timing_error':timing,'timing_by_role_stage':timing_by_role_stage,'timing_by_role':{g:{role:summarize([r['role_error'][role] for r in rr]) for role in ROLES} for g,rr in groups.items()},'timing_by_stage':{g:{k:summarize([r['stage_error'][k] for r in rr]) for k in STAGES} for g,rr in groups.items()},'task_rows':rows,
            'timing_adjudicated_tasks':len(disputed),'critical_item_agreement':{'agree':agreement,'total':nitems,'fraction':agree,'task_rows':grade_rows},
            'progression_numeric_checks_pass':not failures,'flags':failures,'main_enrollment_authorized':False,
            'interpretation':'Constructed software check only' if record_kind=='constructed_test' else 'Numeric/structural intake only; actual provenance and independence require review'}


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('bundle',type=Path); p.add_argument('--roster',type=Path,required=True); p.add_argument('--allocation',type=Path,required=True); p.add_argument('--evidence-root',type=Path,required=True); p.add_argument('--aic',type=Path,action='append',default=[]); p.add_argument('--output',type=Path,required=True); args=p.parse_args()
    result=pilot_intake(load(args.bundle),args.roster,args.allocation,args.evidence_root,args.aic)
    result['input_files_sha256']={k:digest(v) for k,v in {'bundle':args.bundle,'roster':args.roster,'allocation':args.allocation}.items()}
    args.output.write_text(json.dumps(result,indent=2)+'\n'); print(json.dumps({k:result[k] for k in ('record_kind','cohort_dyads','cohort_tasks','progression_numeric_checks_pass','main_enrollment_authorized','flags')}))

if __name__=='__main__': main()
