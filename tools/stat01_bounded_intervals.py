#!/usr/bin/env python3
"""Pre-pilot stress screen; no human observations or main-method selection."""
from pathlib import Path
import sys,json,hashlib,math,platform
from fractions import Fraction
from datetime import datetime,timezone
import numpy as np
from scipy.special import rel_entr
from scipy.stats import t
from scipy.optimize import brentq
import scipy
A=.05

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,x):p.write_text(json.dumps(x,indent=2,allow_nan=False)+'\n')
def target(s):
    shares=[]
    for a in ('ai','human'):
        p=[Fraction(str(x)) for x in s[a]['probabilities']];assert sum(p)==1
        v=s[a]['profiles_minutes'];shares.append(sum(z*w[0] for z,w in zip(p,v))/sum(z*w[1] for z,w in zip(p,v)))
    return shares[0]/shares[1]
def check(d,l,n,dm,bm):
    if n<2 or np.any(~np.isfinite(d)|~np.isfinite(l)|(d<0)|(l<d)|(d>dm+1e-9)|(l-d>bm+1e-9)|(l>360+1e-9)):raise ValueError('outside envelope')
def kl(r,d,l,dm,bm):
    w=(1-r)*dm+r*bm;q=r*bm/w;z=np.clip(((1-r)*d+r*(bm-(l-d)))/w,0.,1.)
    return rel_entr(z,q)+rel_entr(1-z,1-q)
def arm_kl(d,l,n,dm,bm):
    check(d,l,n,dm,bm);r=np.divide(d,l,out=np.full_like(d,.5),where=l>0);h=math.log(4/A)/n
    lo=np.zeros_like(r);hi=r.copy()
    for _ in range(45):
        m=(lo+hi)/2;b=kl(m,d,l,dm,bm)>h;lo=np.where(b,m,lo);hi=np.where(b,hi,m)
    lower=lo
    lo=r.copy();hi=np.ones_like(r)
    for _ in range(45):
        m=(lo+hi)/2;b=kl(m,d,l,dm,bm)>h;hi=np.where(b,m,hi);lo=np.where(b,lo,m)
    return np.where(l>0,lower,0),np.where(l>0,hi,1)
def arm_hoeffding(d,l,n,dm,bm):
    check(d,l,n,dm,bm);b=l-d;k=math.sqrt(math.log(8/A)/(2*n))
    dl=np.maximum(0,d-dm*k);du=np.minimum(dm,d+dm*k);bl=np.maximum(0,b-bm*k);bu=np.minimum(bm,b+bm*k)
    return np.divide(dl,dl+bu,out=np.zeros_like(dl),where=dl+bu>0),np.divide(du,du+bl,out=np.ones_like(du),where=du+bl>0)
def factor_bounds(a,h):
    al,au=a;hl,hu=h;lo=np.divide(al,hu,out=np.zeros_like(al),where=hu>0);hi=np.divide(au,hl,out=np.full_like(au,np.inf),where=hl>0)
    with np.errstate(divide='ignore'):return np.log(lo),np.log(hi)
def original(cnt,p,n):
    d=cnt@p[:,0];l=cnt@p[:,1];dm=d/n;lm=l/n;delta=np.log(d/l)
    v=np.sum(cnt*(p[:,0][None,:]/dm[:,None]-p[:,1][None,:]/lm[:,None])**2,axis=1)/(n*(n-1))
    with np.errstate(invalid='ignore',divide='ignore'):j=np.where(cnt>0,np.log((d[:,None]-p[:,0][None,:])/(l[:,None]-p[:,1][None,:])),0.)
    jm=(cnt*j).sum(1)/n;jv=(n-1)/n*(cnt*(j-jm[:,None])**2).sum(1)
    return dm,lm,delta,v,jv
def approx(a,h,n):
    delta=a[2]-h[2];v=a[3]+h[3];jv=a[4]+h[4];valid=v>np.finfo(float).eps;jvalid=jv>np.finfo(float).eps
    df=np.divide(v*v,(a[3]**2+h[3]**2)/(n-1),out=np.full_like(v,np.nan),where=valid)
    w=np.where(valid,t.ppf(.975,df)*np.sqrt(v),np.nan);jw=np.where(jvalid,t.ppf(.975,n-1)*np.sqrt(jv),np.nan)
    return delta,{'delta_Welch':(delta-w,delta+w),'jackknife':(delta-jw,delta+jw)}
def metrics(lo,hi,delta,truth,omitted):
    valid=~np.isnan(lo)&~np.isnan(hi)&(lo<=hi);finite=valid&np.isfinite(lo)&np.isfinite(hi);cov=valid&(lo<=truth)&(truth<=hi)
    precise=finite&(np.maximum(delta-lo,hi-delta)<=math.log(1.10)+1e-12)&(lo<=delta)&(delta<=hi)
    n=len(lo);c=int(cov.sum());p=c/n;z=1.959963984540054;wilson=(p+z*z/(2*n)-z*math.sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)
    width=np.median(np.where(valid,hi-lo,np.inf))
    return {'covered':c,'coverage':p,'coverage_mcse':math.sqrt(p*(1-p)/n),'wilson_lower_95':wilson,'defined':int(valid.sum()),'conditional_coverage_defined':float(cov.sum()/valid.sum()) if valid.any() else None,'finite':int(finite.sum()),'unbounded':int((valid&~finite).sum()),'median_log_width_finite':float(np.median((hi-lo)[finite])) if finite.any() else None,'median_log_width_all':float(width) if np.isfinite(width) else None,'precise_count':int(precise.sum()),'precise_fraction':float(precise.mean()),'joint_screen_pass':bool(wilson>=.94 and precise.mean()>=.90),'omitted_rare_count':int(omitted.sum()) if omitted is not None else None,'coverage_if_any_rare_omitted':float(cov[omitted].mean()) if omitted is not None and omitted.any() else None}
def crosscheck():
    rng=np.random.default_rng(14112701);diff=0.;count=0
    for dm,bm in [(360.,360.),(80.,200.)]:
      for n in [16,64,128]:
        for i in range(12):
          d=float(rng.uniform(.01,dm*.8));b=float(rng.uniform(.01,bm*.15));l=d+b;low,high=arm_kl(np.array([d]),np.array([l]),n,dm,bm)
          def f(r):
              w=(1-r)*dm+r*bm;q=r*bm/w;p=q+(d-r*l)/w
              return p*math.log(p/q)+(1-p)*math.log((1-p)/(1-q))-math.log(4/A)/n
          r=d/l;a=brentq(f,1e-14,r,xtol=1e-14) if f(1e-14)>0 else 0.;z=brentq(f,r,1-1e-14,xtol=1e-14) if f(1-1e-14)>0 else 1.
          diff=max(diff,abs(a-low[0]),abs(z-high[0]));count+=2;assert low[0]<=r<=high[0]
    assert diff<1e-10
    for d,l in [(0.,0.),(0.,120.),(80.,80.),(80.,280.),(360.,360.)]:
        a=arm_kl(np.array([d]),np.array([l]),16,360,360);assert 0<=a[0][0]<=a[1][0]<=1
        if l==0:assert (a[0][0],a[1][0])==(0,1)
        elif d==0:assert a[0][0]==0
        elif d==l:assert a[1][0]==1
        count+=1
    try:arm_kl(np.array([81.]),np.array([100.]),16,80,200)
    except ValueError:count+=1
    else:raise AssertionError('cap violation missed')
    return {'checks':count,'max_endpoint_abs_difference':diff,'method':'scalar formula and Brent vs vector bisection; edge/cap checks'}
def main():
    root=Path(sys.argv[1]);out=Path(sys.argv[2]);out.mkdir(parents=True,exist_ok=True);assert not (out/'RESULTS.json').exists()
    p4=root/'evidence/p4/interval_simulation';cfgpath=out/'CONFIG_FROZEN.json';cfg=json.loads(cfgpath.read_text());freeze=json.loads((out/'FREEZE.json').read_text());assert freeze['config_sha256']==sha(cfgpath) and freeze['script_sha256']==sha(Path(__file__))
    checks=crosscheck();started=datetime.now(timezone.utc).isoformat();cells=[];new=0;reuse=0;maxold=0.;rngs=np.random.SeedSequence(cfg['seed']).spawn(len(cfg['scenarios'])*len(cfg['n_per_arm']));idx=0
    for s in cfg['scenarios']:
      ft=target(s);truth=math.log(float(ft))
      for n in cfg['n_per_arm']:
        rng=np.random.default_rng(rngs[idx]);idx+=1;old=p4/f"REPLICATES_{s['id']}_n{n}.npz";reused=old.exists() and s['id'] in cfg['reused_scenario_ids']
        if reused:
            with np.load(old) as obj:data={k:obj[k] for k in obj.files}
            counts={a:data['counts_'+a] for a in ('ai','human')};reuse+=len(counts['ai'])
        else:counts={a:rng.multinomial(n,s[a]['probabilities'],size=cfg['replications_per_cell']).astype(np.int16) for a in ('ai','human')};new+=len(counts['ai'])
        for a in ('ai','human'):
            p=np.asarray(s[a]['profiles_minutes']);assert np.all(p[:,0]>0) and np.all(p[:,0]<=80) and np.all(p[:,1]-p[:,0]>=0) and np.all(p[:,1]-p[:,0]<=200) and np.all(p[:,1]<=360) and np.all(counts[a].sum(1)==n)
        arms={a:original(counts[a],np.array(s[a]['profiles_minutes'],float),n) for a in ('ai','human')};delta,intervals=approx(arms['ai'],arms['human'],n)
        if reused:
            for m,key in [('delta_Welch','primary'),('jackknife','jackknife')]:
                for arr,side in zip(intervals[m],('low','high')):
                    exp=data[key+'_'+side];assert np.allclose(arr,exp,atol=1e-9,rtol=1e-9,equal_nan=True);maxold=max(maxold,float(np.nanmax(np.abs(arr-exp))))
        for m,fn,dm,bm in [('marginal_Hoeffding_cap360',arm_hoeffding,360.,360.),('paired_KL_cap360',arm_kl,360.,360.),('paired_KL_conditional80_200',arm_kl,80.,200.)]:
            limits={a:fn(arms[a][0],arms[a][1],n,dm,bm) for a in ('ai','human')};intervals[m]=factor_bounds(limits['ai'],limits['human'])
        omitted=((counts['ai'][:,-1]==0)|(counts['human'][:,-1]==0)) if s.get('rare_profile_last') else None
        ms={m:metrics(*pair,delta,truth,omitted) for m,pair in intervals.items()};file=f"REPLICATES_{s['id']}_n{n}.npz";np.savez_compressed(out/file,counts_human=counts['human'],counts_ai=counts['ai'],delta=delta,**{m+'_'+side:arr for m,pair in intervals.items() for side,arr in zip(('low','high'),pair)})
        f=np.exp(delta);cells.append({'scenario':s['id'],'n_per_arm':n,'replications':len(delta),'reused_p4_draws':reused,'F_exact':str(ft),'F':float(ft),'factor_bias':float(f.mean()-float(ft)),'factor_bias_mcse':float(f.std(ddof=1)/np.sqrt(len(f))),'methods':ms,'file':file})
    result={'record_kind':'simulated','human_observations':0,'configuration_sha256':sha(cfgpath),'reused_replications':reuse,'new_replications':new,'total_replications':reuse+new,'interval_evaluations':5*(reuse+new),'crosscheck':checks,'old_interval_max_endpoint_abs_difference':maxold,'cells':cells};save(out/'RESULTS.json',result);save(out/'EXECUTION_RECEIPT.json',{'started_utc':started,'finished_utc':datetime.now(timezone.utc).isoformat(),'python':platform.python_version(),'numpy':np.__version__,'scipy':scipy.__version__,'freeze_sha256':sha(out/'FREEZE.json'),'outputs':[{'file':p.name,'sha256':sha(p),'bytes':p.stat().st_size} for p in sorted(out.iterdir()) if p.is_file() and p.name!='EXECUTION_RECEIPT.json']});print(json.dumps({k:v for k,v in result.items() if k!='cells'},indent=2))
if __name__=='__main__':main()
