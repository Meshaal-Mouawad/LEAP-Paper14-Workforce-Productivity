#!/usr/bin/env python3
from pathlib import Path
import json,math,hashlib,numpy as np
r=Path(__file__).resolve().parents[1]/"evidence/stat01_delta"
x=json.loads((r/"RESULTS.json").read_text());rec=json.loads((r/"EXECUTION_RECEIPT.json").read_text());assert all(hashlib.sha256((r/o["file"]).read_bytes()).hexdigest()==o["sha256"] for o in rec["outputs"]);count=0
for c in x["cells"]:
    with np.load(r/c["file"]) as a:
        t=math.log(c["F"]);d=a["delta"]
        for m,v in c["methods"].items():
            lo=a[m+"_low"];hi=a[m+"_high"];finite=np.isfinite(lo)&np.isfinite(hi);cov=(lo<=t)&(t<=hi);prec=finite&(lo<=d)&(d<=hi)&(d-lo<=math.log(1.10)+1e-12)&(hi-d<=math.log(1.10)+1e-12)
            assert cov.sum()==v["covered"] and prec.sum()==v["precise_count"] and finite.sum()==v["finite"]
            count+=len(d)
assert count==1400000
print(f"{count:,} interval coverage/precision records verified")
