#!/usr/bin/env python3
"""Run constructed, non-human validation and targeted refusal tests."""
import copy,json,tempfile,unittest
from pathlib import Path
from pilot_intake import ROOT,load,pilot_intake
from build_pilot_intake_fixture import build

class IntakeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(); cls.base=Path(cls.tmp.name); cls.b=build(cls.base); cls.raw=cls.base/'raw_constructed'; cls.roster=ROOT/'fixtures/constructed_roster_12.json'; cls.alloc=ROOT/'fixtures/constructed_pilot_allocation.json'
    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()
    def setUp(self): self.x=copy.deepcopy(self.b)
    def run_intake(self): return pilot_intake(self.x,self.roster,self.alloc,self.raw)
    def reject(self,pattern):
        with self.assertRaisesRegex(ValueError,pattern): self.run_intake()
    def flag(self,pattern):
        z=self.run_intake(); self.assertFalse(z['progression_numeric_checks_pass']); self.assertTrue(any(pattern in f for f in z['flags']),z['flags']); self.assertFalse(z['main_enrollment_authorized'])
    def first(self):return self.x['records']['capture']['tasks'][0]['task_id']
    def test_01_full_pilot(self):
        z=self.run_intake(); self.assertTrue(z['progression_numeric_checks_pass']); self.assertEqual(z['cohort_dyads'],12);self.assertEqual(z['cohort_tasks'],48);self.assertEqual(z['record_versions_verified'],4);self.assertEqual(z['timing_adjudicated_tasks'],2); self.assertEqual(z['critical_item_agreement']['total'],384); self.assertEqual(z['critical_item_agreement']['agree'],380);self.assertFalse(z['main_enrollment_authorized']);self.assertEqual(z['record_kind'],'constructed_test')
    def test_02_wrong_arm(self):
        d=self.x['records']['capture']['dyads'][0];d['arm']='human' if d['arm']=='ai' else 'ai';self.reject('Wrong assigned arm')
    def test_03_wrong_form(self):
        self.x['records']['capture']['tasks'][0]['form_id']='MEMO_A';self.reject('Wrong task portfolio/order')
    def test_04_wrong_family(self):
        self.x['records']['capture']['tasks'][0]['family']='other';self.reject('Wrong task family')
    def test_05_missing_phase_log(self):
        self.x['phase_logs'].pop();self.reject('Missing or extra phase logs')
    def test_06_invalid_phase_duration(self):
        self.x['phase_logs'][0]['phases'][0]['end_ms']+=20*60000;self.flag('phase cap exceeded')
    def test_07_phase_discontinuity(self):
        self.x['phase_logs'][0]['phases'][1]['start_ms']+=1000;self.flag('phase discontinuity')
    def test_08_reference_identity_changed(self):
        self.x['records']['coder1']['tasks'][0]['contribution_id']='OTHER';self.reject('Reference changed task identity')
    def test_09_source_hash(self):
        self.x['records']['capture']['evidence_sources'][0]['sha256']='a'*64;self.reject('Evidence hash mismatch')
    def test_10_packet_hash(self):
        k=next(iter(self.x['packet_hashes']));self.x['packet_hashes'][k]='b'*64;self.reject('Packet hashes mismatch')
    def test_11_rubric_hash(self):
        self.x['rubric_sha256']='b'*64;self.reject('Rubric identity mismatch')
    def test_12_unresolved_timing_disagreement(self):
        self.x['timing_adjudications'].pop();self.reject('Unresolved or extraneous timing')
    def test_13_unresolved_grader_disagreement(self):
        g=next(g for g in self.x['grades'] if g['adjudicated']);g['adjudicated']={};self.reject('Critical disagreement unresolved')
    def test_14_wrong_grade_version(self):
        self.x['grades'][0]['endpoint_sha256']='b'*64;self.reject('Grading is bound to wrong endpoint')
    def test_15_wrong_critical_roster(self):
        self.x['grades'][0]['grader1'].pop(next(iter(self.x['grades'][0]['grader1'])));self.reject('Incorrect critical-item roster')
    def test_16_quality_inconsistent(self):
        r=self.x['records']['reference']['tasks'][0];r['quality_pass']=not r['quality_pass'];self.reject('Unresolved or extraneous timing|Reference critical-pass flag disagrees')
    def test_17_pseudodata_relabel(self):
        self.x['record_kind']='human_observation';self.reject('Mixed constructed/observed input')
    def test_18_same_staff(self):
        self.x['roles']['coder2']=self.x['roles']['coder1'];self.reject('Non-independent coder or grader IDs')
    def test_19_capture_gap(self):
        r=self.x['records']['capture'];r['intervals'].pop(0);self.flag('incomplete physical capture')
    def test_20_unknown_stage(self):
        r=self.x['records']['capture'];next(i for i in r['intervals'] if i['stage']=='D')['stage']='U';self.flag('unresolved active stage')
    def test_21_acceptance_mismatch(self):
        r=self.x['records']['capture'];t=r['tasks'][0];t['terminal_status']='rejected';next(d for d in r['acceptance_decisions'] if d['decision_id']==t['final_decision_id'])['decision']='reject';self.flag('operational acceptance/version mismatch')
    def test_22_stage_swap_not_hidden(self):
        r=self.x['records']['capture'];i=next(i for i in r['intervals'] if i['stage']=='V');task=i['allocations'][0]['task_id'];i['stage']='VR';z=self.run_intake();row=next(row for row in z['task_rows'] if row['task_id']==task);self.assertEqual(row['absolute_relative_error'],0);self.assertGreater(row['stage_error']['V'],0);self.assertGreater(row['stage_error']['VR'],0)
    def test_23_p90_failure(self):
        r=self.x['records']['capture']; ts={t['task_id'] for t in r['tasks'][:8]}
        for i in r['intervals']:
            if i['allocations'][0]['task_id'] in ts and i['stage']=='V':i['stage']=None;i['effort_state']='required_availability'
        self.flag('Pooled p90 timing error exceeds 10%')
    def test_24_bad_ordinal(self):
        self.x['grades'][0]['ordinal_scores']['grader1']['clarity']=5;self.reject('Invalid ordinal scores')
    def test_25_missing_grade_evidence(self):
        self.x['grades'][0]['grading_evidence_refs']['grader1']=[];self.reject('Missing grading source evidence')
    def test_26_roster_seed_tampered(self):
        orig=self.alloc; p=self.base/'tamper.json'; a=load(orig);a['seed']+=1;p.write_text(json.dumps(a)); self.alloc=p; self.reject('Allocation does not reproduce')
    def test_27_missing_task(self):
        # All records and references must match, so deleting a task with its dependencies must fail the cohort size check.
        r=self.x['records']['capture']; t=r['tasks'].pop()['task_id'];r['intervals']=[i for i in r['intervals'] if all(a['task_id']!=t for a in i['allocations'])];r['versions']=[v for v in r['versions'] if v['task_id']!=t];r['acceptance_decisions']=[d for d in r['acceptance_decisions'] if d['task_id']!=t];self.reject('Missing or extra tasks')
    def test_28_low_critical_agreement(self):
        for g in self.x['grades']:
            for k,v in g['grader1'].items():
                g['grader2'][k]=not v
                g['adjudicated'][k]={'pass':v,'reason':'Constructed low agreement test','adjudicator_id':self.x['roles']['grade_adjudicator'],'evidence_refs':g['grading_evidence_refs']['grader1']}
        self.flag('Raw critical-item agreement below 90%')
    def test_29_grade_dispute_correctly_detected(self):
        g=self.x['grades'][0];k=next(k for k in g['grader1'] if g['grader1'][k]==g['grader2'][k]);g['grader2'][k]=not g['grader2'][k];self.reject('Critical disagreement unresolved')
    def test_30_staff_worker_overlap(self):
        self.x['roles']['coder1']=self.x['records']['capture']['actors'][0]['actor_id'];self.reject('Research staff overlaps task workers')

if __name__=='__main__': unittest.main(verbosity=2)
