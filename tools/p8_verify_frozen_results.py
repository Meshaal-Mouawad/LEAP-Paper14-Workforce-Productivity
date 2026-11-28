import json, hashlib, pathlib, math, sys
from fractions import Fraction
import numpy as np
from scipy.stats import t
root=pathlib.Path(sys.argv[1]); sim=root/'evidence/p4/interval_simulation'; r=json.loads((sim/'RESULTS.json').read_text()); cfg=r['configuration']; rec=json.loads((sim/'EXECUTION_RECEIPT.json').read_text())
assert all(hashlib.sha256((sim/o['file']).read_bytes()).hexdigest()==o['sha256'] for o in rec['outputs'])
assert rec['simulation_script_sha256']==hashlib.sha256((root/'tools/p4_interval_simulation.py').read_bytes()).hexdigest()
assert rec['reference_script_sha256']==hashlib.sha256((root/'tools/plan_and_analyse.py').read_bytes()).hexdigest()
checks=[]
for c in r['cells']:
    n=c['n_per_arm']; data=np.load(sim/c['replicate_file']); sc=next(x for x in cfg['scenarios'] if x['id']==c['scenario_id']); arms={}; truth={}
    for a in ('human','ai'):
        cnt=data['counts_'+a].astype(float); p=np.array(sc[a]['profiles_minutes'],float); assert np.all(cnt.sum(1)==n) and len(cnt)==10000
        sd=cnt@p[:,0]; sl=cnt@p[:,1]; assert np.all(sd>0) and np.all(sl>=sd)
        v=np.sum(cnt*(p[:,0][None,:]/(sd[:,None]/n)-p[:,1][None,:]/(sl[:,None]/n))**2,axis=1)/(n*(n-1))
        j=np.log((sd[:,None]-p[:,0][None,:])/(sl[:,None]-p[:,1][None,:])); jm=(cnt*j).sum(1)/n; jvar=(n-1)/n*(cnt*(j-jm[:,None])**2).sum(1)
        arms[a]=(np.log(sd/sl),v,jvar)
        pr=[Fraction(str(x)) for x in sc[a]['probabilities']]; d=sum(z*Fraction(str(x[0])) for z,x in zip(pr,p)); l=sum(z*Fraction(str(x[1])) for z,x in zip(pr,p)); truth[a]=d/l
    ft=truth['ai']/truth['human']; assert str(ft)==c['truth']['F_exact']; target=math.log(float(ft))
    delta=arms['ai'][0]-arms['human'][0]; factor=np.exp(delta); v=arms['ai'][1]+arms['human'][1]; jv=arms['ai'][2]+arms['human'][2]
    df=v*v/(arms['ai'][1]**2/(n-1)+arms['human'][1]**2/(n-1)); h=t.ppf(.975,df)*np.sqrt(v); jh=t.ppf(.975,n-1)*np.sqrt(jv)
    assert np.allclose(factor,data['factor'],rtol=1e-12,atol=1e-12)
    row={'scenario':c['scenario_id'],'n_per_arm':n,'replications':len(delta),'exact_target':str(ft),'factor_max_abs_diff':float(np.max(np.abs(factor-data['factor'])))}
    for label,half in [('primary',h),('jackknife',jh)]:
        lo=delta-half; hi=delta+half; assert np.all(np.isfinite(lo)) and np.all(np.isfinite(hi)); assert np.allclose(lo,data[label+'_low'],rtol=1e-9,atol=1e-9) and np.allclose(hi,data[label+'_high'],rtol=1e-9,atol=1e-9)
        count=int(np.sum((lo<=target)&(target<=hi))); assert count==c[label]['covered_count']; coverage=count/len(delta); se=math.sqrt(coverage*(1-coverage)/len(delta)); assert math.isclose(se,c[label]['coverage_monte_carlo_se'],rel_tol=1e-12)
        assert math.isclose(float(np.median(hi-lo)),c[label]['median_log_interval_width_defined'],rel_tol=1e-9,abs_tol=1e-9)
        row[label]={'covered':count,'coverage_percent':100*coverage,'mc_se_percent':100*se,'all_finite':True,'max_endpoint_diff':float(max(np.max(np.abs(lo-data[label+'_low'])),np.max(np.abs(hi-data[label+'_high']))))}
    checks.append(row)
a=json.loads((root/'evidence/p4/accounting_derivation/RESULTS.json').read_text()); results=[]
for e in a['constructed_examples']:
    h=Fraction(e['Y_H']*60,e['D_H_minutes']+e['B_H_minutes']); ai=Fraction(e['Y_AI']*60,e['D_AI_minutes']+e['B_AI_minutes']); ratio=ai/h; prod=Fraction(e['Y_AI'],e['D_AI_minutes'])/Fraction(e['Y_H'],e['D_H_minutes']); assert str(h)==e['P_H_tasks_per_person_hour'] and str(ai)==e['P_AI_tasks_per_person_hour'] and str(ratio)==e['R_full'] and str(ratio/prod)==e['F']; results.append({'case':e['case'],'ratio':str(ratio),'factor':str(ratio/prod)})
print(json.dumps({'review_type':'fresh coordinator numerical audit; separately derived count-weighted computation, no new human study','record_kind':'recomputation_of_frozen_simulation_and_constructed_examples','receipt_outputs_verified':len(rec['outputs']),'simulated_experiments_recomputed':sum(x['replications'] for x in checks),'intervals_recomputed':2*sum(x['replications'] for x in checks),'cells':checks,'constructed_examples':results,'no_human_observations':True},indent=2))
