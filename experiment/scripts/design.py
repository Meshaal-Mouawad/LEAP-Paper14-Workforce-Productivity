"""Generate the pre-outcome case bank and randomized assignments (stdlib only)."""
from pathlib import Path
from random import Random
import json
from fractions import Fraction

ROOT=Path(__file__).resolve().parents[1]
def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False)+"\n")

QUEUE = """For a queue case take the highest approved revision effective on or before cutoff_day. Ignore proposals even if newer. This covers all and only this period. 'processed' includes returned items. Net accepted = processed minus returned; the closing backlog = opening + incoming minus net accepted. Calculate percentages using incoming for net completion, and opening for backlog change. Count returned items once. Report these eight fields: source (revision ID), net (items), net_pct, close, change (closing minus opening), change_pct, returns_rule (one of once, twice, omit), and trend (build, flat, draw if the closing backlog grows, stays fixed, or falls). Round percentages to two decimals."""
LABOR = """For a labor case count unique accepted tasks, using the latest decision per task at or before cutoff_day. Repeated acceptance of a task counts it once; revoked means zero until reaccepted. Labor intervals are half-open clock minutes, all in one period and before cutoff, for the same pool of jobs. Only counted activities produce, verify, correct and close are operational; exclude waiting and research. Count the union per worker for 'all_minutes', then sum across workers including overlapping intervals of different workers. 'production_minutes' is the sum of same-worker unions for produce alone. Flags for operational activity supersede concurrent waiting/research. Report eight fields: accepted (tasks), production_minutes, all_minutes, extra_minutes (all minus production), prod_rate (accepted tasks per production hour), full_rate (accepted tasks per operational hour), boundary_effect (lower, equal or higher for full_rate compared with prod_rate), and source (the decision ledger ID). Round rate fields to two decimals."""
GENERAL = """Read each constructed case independently. Use only the supplied material. Work without an external calculator, code, other agents or external information; both workflow roles have these same restrictions. File operations are permitted only to read the assigned packet and record your own response. Return literal JSON, one object per case, retaining case_id and exactly the fields specified. Do not explain your reasoning."""
RANDOM=Random(14154)
def r2(n,d): return round(float(Fraction(n,d)),2)
def minutes(entries, production=False):
    work={}
    for w,s,e,k in entries:
        if k in (['produce'] if production else ['produce','correct','verify','close']):
            work.setdefault(w,set()).update(range(s,e))
    return sum(map(len,work.values()))
def case(i,kind):
    ident=f"C{i:02d}"
    if kind=='queue':
        op=RANDOM.randrange(21,112); inc=RANDOM.randrange(68,153); ret=RANDOM.randrange(3,24)
        delta=[-7,0,9,17,-5,13][(i//2)%6]; proc=inc+ret-delta
        current=dict(opening=op,incoming=inc,processed=proc,returned=ret)
        old=dict(current,returned=ret-2); future=dict(current,opening=op+5); proposed=dict(current,processed=proc+2)
        name=lambda n:f"{ident}-R{n}"
        cut=RANDOM.randrange(13,24); last=RANDOM.choice([2,3,4,5]); previous=last-1
        rec=[[name(last+2),last+2,'proposed',cut,proposed],[name(previous),previous,'approved',cut-4,old],[name(last+1),last+1,'approved',cut+2,future],[name(last),last,'approved',cut-1,current]]
        RANDOM.shuffle(rec); net=proc-ret; close=op+inc-net; ch=close-op
        src={'case_id':ident,'type':kind,'cutoff_day':cut,'columns':['id','revision','status','effective_day','counts'],'revisions':rec}
        key=dict(source=name(last),net=net,net_pct=r2(100*net,inc),close=close,change=ch,change_pct=r2(100*ch,op),returns_rule='once',trend='build' if ch>0 else ('draw' if ch<0 else 'flat'))
    else:
        cut=RANDOM.randrange(10,24); led='D-'+str(1200+13*i)
        decisions=[['T1',cut-5,'accept'],['T1',cut-2,'accept'],['T2',cut-3,'accept'],['T2',cut-1,'revoke'],['T3',cut-2,'accept'],['T3',cut+1,'revoke'],['T4',cut+1,'accept']]
        if i%4==0: decisions.append(['T2',cut,'accept'])
        if i%3!=0: decisions.append(['T5',cut-4,'accept'])
        RANDOM.shuffle(decisions)
        d={}
        for t,day,act in sorted(decisions,key=lambda q:q[1]):
            if day<=cut:d[t]=act
        accepted=sum(a=='accept' for a in d.values()); s=RANDOM.randrange(0,9); prod=RANDOM.randrange(16,36)
        a=s+prod
        rows=[['A',s,a,'produce'],['A',a-6,a+4,'produce'],['A',a+1,a+RANDOM.randrange(8,16),'correct'],['B',s+3,s+RANDOM.randrange(11,20),'verify'],['B',s+7,s+RANDOM.randrange(15,26),'close'],['A',a-4,a+17,'waiting'],['C',s,s+43,'research']]
        if i%8==0: rows.append(['B',s+2,s+9,'produce'])
        RANDOM.shuffle(rows); p=minutes(rows,True); f=minutes(rows)
        src={'case_id':ident,'type':kind,'cutoff_day':cut,'ledger_id':led,'decision_columns':['task','day','ruling'],'decisions':decisions,'interval_columns':['worker','start_min','end_min','activity'],'intervals':rows}
        key=dict(accepted=accepted,production_minutes=p,all_minutes=f,extra_minutes=f-p,prod_rate=r2(60*accepted,p),full_rate=r2(60*accepted,f),boundary_effect='lower' if f>p else 'equal',source=led)
    return src,key

def main():
    for d in ('packets','private','receipts','returns','results'): (ROOT/d).mkdir(exist_ok=True)
    srcs={};keys={}
    for i in range(1,37):
        src,key=case(i,'queue' if i%2 else 'labor');srcs[src['case_id']]=src;keys[src['case_id']]=key
    core=[[f'C{i:02d}' for i in range(1+s,25,2)] for s in (0,1)]
    for items in core: RANDOM.shuffle(items)
    assignments={}; grouped=[]
    for b in range(4):
        ids=core[0][3*b:3*b+3]+core[1][3*b:3*b+3];RANDOM.shuffle(ids);grouped.append(ids)
        bid=f'P{b+1}';assignments[bid]=ids
        dump(ROOT/'packets'/f'{bid}.json',{'directions':GENERAL,'queue_rule':QUEUE,'labor_rule':LABOR,'cases':[srcs[k] for k in ids]})
    # Rotate one block between reviewers for every producer, yielding 4*6 cases.
    # Shuffled balanced redraw prevents prior packet order from revealing producers.
    rbank=[k for block in grouped for k in block];q=[k for k in rbank if srcs[k]['type']=='queue'];l=[k for k in rbank if srcs[k]['type']=='labor'];RANDOM.shuffle(q);RANDOM.shuffle(l)
    for b in range(4):
        ids=q[3*b:3*b+3]+l[3*b:3*b+3];RANDOM.shuffle(ids);assignments[f'R{b+1}']=ids
    challenge=[f'C{i:02d}' for i in range(25,37)];RANDOM.shuffle(challenge)
    prov={}
    for n,k in enumerate(challenge):
        answer=dict(keys[k]); key=None
        if n%3!=2:
            fields=['source','change_pct','close','returns_rule'] if srcs[k]['type']=='queue' else ['accepted','all_minutes','full_rate','source']
            key=fields[(n//3+n%3)%len(fields)];v=answer[key]
            answer[key]=(v+1 if isinstance(v,int) else round(v+0.75,2)) if isinstance(v,(int,float)) else ('twice' if key=='returns_rule' else k+'-OLD')
        prov[k]={'original':answer,'seeded_field':key}
    for b in range(2):
        ids=challenge[b*6:b*6+6];RANDOM.shuffle(ids);assignments[f'D{b+1}']=ids
    dump(ROOT/'private/keys.json',keys);dump(ROOT/'private/cases.json',srcs);dump(ROOT/'private/assignment.json',assignments);dump(ROOT/'private/challenges.json',prov)
    dump(ROOT/'private/rules.json',dict(directions=GENERAL,queue_rule=QUEUE,labor_rule=LABOR))
if __name__=='__main__': main()
