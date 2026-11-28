#!/usr/bin/env python3
"""Export information-equivalent JSON records; this is not a tested audit UI."""
import argparse
import copy
import hashlib
import json
from pathlib import Path

from reconcile_worklog import reconcile


def normalize(view):
    return copy.deepcopy(view["canonical_facts"])


def make_views(record, aic_paths=()):
    reconcile(record, aic_paths=aic_paths)
    canonical=copy.deepcopy(record)
    payload=json.dumps(canonical,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    digest=hashlib.sha256(payload).hexdigest()
    base={"export_schema":"P14-AUDIT-VIEW/0.1","record_kind":record["record_kind"],
          "canonical_sha256":digest,"canonical_facts":canonical}
    conventional=copy.deepcopy(base);conventional["view"]="conventional"
    linked=copy.deepcopy(base);linked["view"]="contribution_linked"
    linked["derived_link_index"]={
        task["task_id"]:{
            "contribution_id":task["contribution_id"],
            "version_ids":[v["version_id"] for v in record["versions"] if v["task_id"]==task["task_id"]],
            "interval_ids":[i["interval_id"] for i in record["intervals"]
                            if any(a["task_id"]==task["task_id"] for a in i["allocations"])],
            "decision_ids":[d["decision_id"] for d in record["acceptance_decisions"] if d["task_id"]==task["task_id"]]
        } for task in record["tasks"]}
    equal=normalize(conventional)==normalize(linked)
    assert equal
    receipt={"record_kind":record["record_kind"],"canonical_sha256":digest,"normalization_equal":equal,
             "new_information_added":False,"derived_index":"Task/version/interval/decision references only",
             "human_audit_performance":"not evaluated"}
    return conventional,linked,receipt


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("record",type=Path)
    p.add_argument("--output-dir",type=Path,required=True);p.add_argument("--aic",type=Path,action="append",default=[])
    args=p.parse_args();views=make_views(json.loads(args.record.read_text()),args.aic);args.output_dir.mkdir(parents=True,exist_ok=True)
    for name,value in zip(["conventional.json","contribution_linked.json","equivalence_receipt.json"],views):
        (args.output_dir/name).write_text(json.dumps(value,indent=2,ensure_ascii=False)+"\n")
    print(json.dumps(views[-1],indent=2))


if __name__=="__main__":main()
