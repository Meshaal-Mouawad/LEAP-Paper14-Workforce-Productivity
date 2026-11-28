#!/usr/bin/env python3
"""Build fixed-format, information-equivalent offline audit prototypes.

No human observations are generated. Research quality fields and their reference
sources are withheld equally. Original validated records remain unchanged.
"""
from __future__ import annotations
import argparse, base64, copy, hashlib, json, mimetypes
from pathlib import Path
from reconcile_worklog import reconcile

ROOT = Path(__file__).resolve().parents[1]
TABLES = ["tasks", "actors", "dyads", "versions", "intervals", "acceptance_decisions", "capture_gaps", "latencies", "evidence_sources"]


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def prepare(record_path, evidence_root, withheld_ids=()):
    raw = record_path.read_bytes()
    record = json.loads(raw)
    if record.get("record_kind") != "constructed_test":
        raise ValueError("This prototype builder is restricted to constructed_test records")
    # Reuse the existing validated instrument. The summary is never embedded in the auditor page.
    result = reconcile(record, evidence_root=evidence_root)
    facts = copy.deepcopy(record)
    withheld = set(withheld_ids)
    withheld.update(t["quality_evidence_ref"] for t in facts["tasks"] if t["quality_evidence_ref"])
    operational_refs = set()
    for row in facts["intervals"] + facts["acceptance_decisions"] + facts["latencies"]:
        operational_refs.update(row.get("evidence_refs", []))
    for row in facts["tasks"]:
        operational_refs.update(row.get("terminal_evidence_refs", []))
    if withheld & operational_refs:
        raise ValueError("A withheld research source is also referenced operationally; separate its operational/redacted evidence before export")
    for task in facts["tasks"]:
        del task["quality_pass"]
        del task["quality_evidence_ref"]
    facts["evidence_sources"] = [s for s in facts["evidence_sources"] if s["source_id"] not in withheld]
    files = []
    for s in facts["evidence_sources"]:
        path = (evidence_root / s["relative_path"]).resolve()
        path.relative_to(evidence_root.resolve())
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != s["sha256"]:
            raise ValueError("Source bytes differ from declared hash")
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        files.append({"source_id":s["source_id"], "name":path.name, "sha256":s["sha256"],
                      "mime":mime, "base64":base64.b64encode(content).decode()})
    validation = {"source_record_sha256":hashlib.sha256(raw).hexdigest(),
                  "source_schema":record["schema_version"], "structural_validation":result["structural_validation"],
                  "evidence_bytes_verified":result["evidence_bytes_verified"],
                  "outcome_totals_exposed":False, "human_measurement_validation":"not established by this build"}
    common = {"prototype_schema":"P14-AUDIT-UI/0.1", "record_kind":record["record_kind"],
              "canonical_facts":facts, "canonical_sha256":digest(facts), "source_files":files,
              "validation":validation, "case_cap_ms":600000,
              "withheld_fields":["tasks[].quality_pass", "tasks[].quality_evidence_ref"],
              "withheld_source_ids":sorted(withheld), "reference_labor_totals_embedded":False}
    return common


STYLE = r"""
*{box-sizing:border-box}body{margin:0;background:#f4f6f8;color:#243b53;font:15px/1.5 Arial,Helvetica,sans-serif}button,input,select,textarea{font:inherit}button{background:#fff;color:#243b53;border:1px solid #bcc9d5;border-radius:6px;padding:7px 10px;cursor:pointer}button:hover{background:#edf3f7}button:disabled{opacity:.5;cursor:default}.primary{background:#243b53;color:white;border-color:#243b53}.primary:hover{background:#304c68}input,select,textarea{border:1px solid #bcc9d5;border-radius:5px;padding:7px;background:#fff;color:#243b53;min-width:0}label{display:block;font-size:13px;font-weight:bold;color:#526779;margin-bottom:4px}textarea{width:100%;min-height:62px;font-family:monospace;font-size:12px}h1{font-size:26px;line-height:1.2;font-weight:600;margin:5px 0 8px}h2{font-size:17px;margin:0 0 10px}h3{font-size:14px;margin:8px 0}.meta{font-size:12px;color:#526779}.page{max-width:1480px;margin:auto;padding:26px}.header{display:flex;justify-content:space-between;gap:20px;align-items:flex-start;margin-bottom:18px}.badge{padding:4px 8px;border:1px solid #aabaca;border-radius:20px;font-size:12px;background:#fff;white-space:nowrap}.card{background:#fff;border:1px solid #d9e2e8;border-radius:10px;padding:18px;margin-bottom:16px;min-width:0}.layout>main,.layout>aside{min-width:0}.layout{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:18px}.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.row>label{margin:0}.muted{color:#60778b}.small{font-size:12px}.tabs{display:flex;flex-wrap:wrap;gap:5px;margin:12px 0}.tabs button{font-size:12px;padding:5px 8px}.tabs .selected{background:#e6eef5;border-color:#829db5}.table-wrap{overflow:auto;max-height:440px;border:1px solid #e2e8ee;border-radius:5px}table{border-collapse:collapse;width:100%;font-size:12px;color:#334e68}th,td{text-align:left;padding:9px;border-bottom:1px solid #e2e8ee;vertical-align:top;min-width:105px}th{position:sticky;top:0;background:#edf3f7;z-index:1;white-space:nowrap;cursor:pointer}th:first-child,td:first-child{min-width:46px}tr:nth-child(even){background:#fafcfe}td code{display:block;font-size:11px;max-width:240px;overflow-wrap:anywhere;white-space:normal}tbody tr:hover{background:#eef4f8}.entry{border:0;background:transparent;text-align:left;padding:0;font:inherit;text-decoration:underline;text-underline-offset:3px}.detail{border:1px solid #d9e2e8;border-radius:6px;padding:12px;background:#fafcfe;max-height:300px;overflow:auto;font:12px/1.45 monospace;white-space:pre-wrap;word-break:break-word}.field{margin-bottom:12px}.field input,.field select{width:100%}.timer{font-size:25px;font-variant-numeric:tabular-nums;letter-spacing:.02em}.nav{background:#f6f9fb}.nav button{font-size:12px}.alert{font-size:12px;color:#8c381c}.status{font-size:12px;font-weight:bold;color:#2e6a4b}.response-card{position:sticky;top:16px}.help{font-size:13px}.help ol{padding-left:20px}summary{font-weight:bold;cursor:pointer}.full{width:100%}.saved{font-size:12px;border-top:1px solid #d9e2e8;margin-top:14px;padding-top:10px}.source-list{display:flex;gap:6px;flex-wrap:wrap}input[type=checkbox]{width:16px;height:16px}.split{display:grid;grid-template-columns:1fr 1fr;gap:10px}.caption{margin:8px 0 12px;font-size:12px}.toolbar input{flex:1;min-width:150px}.result{font-family:monospace;font-size:14px}.error{color:#a43b26}.hidden{display:none!important}@media(max-width:950px){.layout{grid-template-columns:1fr}.response-card{position:static}.page{padding:16px}.header{display:block}.badge{display:inline-block;margin-top:5px}}@media print{body{background:white}.page{max-width:none;padding:0}.layout{display:block}.response-card{position:static}.table-wrap{max-height:none}.card{break-inside:avoid}}
"""

BODY = r"""
<div class="page">
  <header class="header"><div><div class="meta">LEAP PAPER 14 / AUDIT INSTRUMENT</div><h1>Reconstruct the work record</h1><div id="formatTitle" class="muted"></div></div><div class="badge">Constructed demonstration · no human observations</div></header>
  <div class="card help"><details><summary>Common training and accounting rules</summary><ol><li>Reconstruct the selected task's accepted-output status, accepted version and active human labor from the supplied record and sources.</li><li>Count operational active and attended-wait intervals once per worker. Include failed work and D, V, R, VR, H, O and known active U. Record inactive availability and research effort separately.</li><li>Use task allocations and exact version/decision IDs. Check timely acceptance and required closure. Sources and all join keys are available in both formats.</li><li>Use the same table search, column filter, sorting, selected-duration sum and calculator. Research grading and reference labor answers are withheld.</li><li>Enter your auditor ID, choose the assigned case and start. Each case has a ten-minute cap. Export saved responses before closing the page. This constructed two-case demo is a technical prototype.</li></ol></details></div>
  <div class="layout"><main>
  <section id="linkedPanel" class="card nav hidden"><h2>Contribution navigation</h2><div id="navTitle" class="caption"></div><div id="navButtons" class="row"></div><div id="navVersions" class="row" style="margin-top:8px"></div><p class="caption">These routes use the same identifiers and facts available in the tables below.</p></section>
  <section class="card"><div class="row"><h2 style="margin:0">Evidence tables</h2><span id="recordLabel" class="meta"></span></div>
    <div id="tabs" class="tabs"></div>
    <div class="row toolbar"><input id="search" aria-label="Search selected table" placeholder="Search the selected table"><select id="column" aria-label="Filter column"><option value="">Every column</option></select><select id="matchMode" aria-label="Search match mode"><option value="contains">Contains</option><option value="exact">Exact value</option></select><button id="clearFilter">Clear</button></div>
    <p id="tableSummary" class="caption"></p><div id="tableWrap" class="table-wrap"></div>
    <div class="row" style="margin-top:12px"><button id="sumSelected">Sum selected interval durations</button><span id="sumResult" class="result" aria-live="polite"></span></div>
    <p class="caption">The sum uses selected end−start durations. Select the correct operational states and allocations for the question.</p>
  </section>
  <section class="card"><h2>Record and source access</h2><div class="row"><button id="downloadFacts">Export complete audit facts</button><button id="showValidation">Show build validation</button></div><h3>Original supplied files</h3><div id="sources" class="source-list"></div><h3>Selected row / source</h3><div id="detail" class="detail">Select a row identifier or a source file to inspect its complete content.</div><button id="downloadSource" class="hidden" style="margin-top:8px">Download selected source</button></section>
  <section class="card"><h2>Calculator</h2><div class="row toolbar"><input id="expression" aria-label="Calculator expression" placeholder="Example: (120000 + 60000) / 60000"><button id="calculate">Calculate</button><span id="calcResult" class="result" aria-live="polite"></span></div><p class="caption">Milliseconds ÷ 60000 = person-minutes; milliseconds ÷ 3600000 = person-hours.</p></section>
  </main><aside>
  <section class="card response-card"><h2>Audit response</h2><div class="field"><label for="auditor">Auditor ID</label><input id="auditor" value="DEMO-AUDITOR" autocomplete="off"></div><div class="field"><label for="caseSelect">Case to reconstruct</label><select id="caseSelect"></select></div><div class="row"><button id="start" class="primary">Start case</button><span id="timer" class="timer">10:00</span></div><p id="sessionStatus" class="status">Ready</p>
  <fieldset id="responseFields" disabled style="border:0;padding:0;margin:0"><div class="field"><label for="labor">Active human labor (milliseconds)</label><input id="labor" type="number" min="0" step="1" placeholder="Your reconstructed total"></div><div class="field"><label for="accepted">Accepted output</label><select id="accepted"><option value="">Unanswered</option><option value="1">1 — accepted and closed on time</option><option value="0">0 — no accepted output by endpoint</option></select></div><div class="field"><label for="version">Accepted version ID</label><input id="version" placeholder="Version ID, when accepted"></div><div class="field"><label for="stage">Stage totals in ms (JSON, optional)</label><textarea id="stage" placeholder='{"D":0,"V":0,"R":0,"VR":0,"H":0,"O":0,"U":0}'></textarea></div><div class="field"><label for="role">Role totals in ms (JSON, optional)</label><textarea id="role" placeholder='{"producer":0,"reviewer":0}'></textarea></div><div class="field"><label for="evidence">Evidence IDs used</label><input id="evidence" placeholder="Comma-separated source or record IDs"></div><div class="field"><label for="notes">Notes</label><textarea id="notes"></textarea></div><button id="submit" class="primary full">Save and finish case</button></fieldset><p id="formMessage" class="small error"></p><div class="saved"><div id="savedCount">0 saved responses</div><button id="exportResponses" class="full" style="margin-top:8px">Export response JSON</button><div class="caption">The export retains missing fields, cap status and timing. Responses are held in this page until exported.</div></div>
  </section></aside></div><p class="meta">Offline prototype. Fixed assigned format. No external requests. Record facts remain identical between formats.</p>
</div>
"""

SCRIPT = r"""
'use strict';
const F=DATA.canonical_facts, TABLES=['tasks','actors','dyads','versions','intervals','acceptance_decisions','capture_gaps','latencies','evidence_sources'];
const byId=id=>document.getElementById(id), allRows=name=>F[name]||[], text=x=>typeof x==='string'?x:JSON.stringify(x), escapeHTML=x=>String(x).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let table='tasks', sortKey='', descending=false, selected=new Set(), selectedSource=null, active=null, saved=[], currentRows=[];
const responseIds=['labor','accepted','version','stage','role','evidence','notes'];
const snapshot=()=>Object.fromEntries(responseIds.map(id=>[id,byId(id).value]));
const copy=v=>JSON.parse(JSON.stringify(v));
function download(name,content,mime='application/json') {const b=new Blob([content],{type:mime});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);}
function sourceBytes(source) {return Uint8Array.from(atob(source.base64),c=>c.charCodeAt(0));}
function showSource(source) {selectedSource=source;const bytes=sourceBytes(source);let content=source.mime.startsWith('text/')?new TextDecoder().decode(bytes):'Binary file: use Download selected source.';byId('detail').textContent=source.source_id+' | '+source.name+'\nSHA-256: '+source.sha256+'\n\n'+content;byId('downloadSource').classList.remove('hidden');}
function rowKey(row,index){return row.interval_id||Object.values(row)[0]||String(index);}
function exactValue(value,q){if(value!==null&&typeof value==='object')return Object.values(value).some(v=>exactValue(v,q));return String(value??'').toLowerCase()===q;}
function columnsFor(name){const keys=[...new Set(allRows(name).flatMap(Object.keys))];const priorities={tasks:['task_id','contribution_id','dyad_id','terminal_status','final_version_id','final_decision_id'],actors:['actor_id','role'],dyads:['dyad_id','condition','actor_ids'],versions:['version_id','task_id'],intervals:['interval_id','actor_id','scope','effort_state','stage','start_ms','end_ms','allocations'],acceptance_decisions:['decision_id','task_id','version_id'],capture_gaps:['gap_id','actor_id'],latencies:['latency_id','task_id'],evidence_sources:['source_id','kind','relative_path']};const first=(priorities[name]||[]).filter(k=>keys.includes(k));return first.concat(keys.filter(k=>!first.includes(k)));}
function rowsFiltered() {let rows=allRows(table).map((row,index)=>({row,index}));const q=byId('search').value.toLowerCase(),col=byId('column').value;if(q) rows=rows.filter(x=>{const value=col?x.row[col]??'':x.row;return byId('matchMode').value==='exact'?exactValue(value,q):text(value).toLowerCase().includes(q);});if(sortKey)rows.sort((a,b)=>{const av=a.row[sortKey],bv=b.row[sortKey];let v=typeof av==='number'&&typeof bv==='number'?av-bv:text(av??'').localeCompare(text(bv??''),undefined,{numeric:true});return descending?-v:v;});return rows;}
function renderTable() {const cols=columnsFor(table);currentRows=rowsFiltered();byId('tableSummary').textContent=table+' · '+currentRows.length+' of '+allRows(table).length+' rows · click a column heading to sort';byId('tableWrap').innerHTML='<table><thead><tr><th>'+ (table==='intervals'?'Select':'Row')+'</th>'+cols.map(k=>'<th tabindex="0" data-sort="'+escapeHTML(k)+'">'+escapeHTML(k)+(sortKey===k?(descending?' ▼':' ▲'):'')+'</th>').join('')+'</tr></thead><tbody>'+currentRows.map(({row,index},pos)=>'<tr><td>'+(table==='intervals'?'<input aria-label="Select '+escapeHTML(row.interval_id)+'" type="checkbox" data-select="'+escapeHTML(row.interval_id)+'" '+(selected.has(row.interval_id)?'checked':'')+'>':'<button class="entry" data-detail="'+pos+'">'+(pos+1)+'</button>')+'</td>'+cols.map((k,ci)=>'<td>'+(ci===0?'<button class="entry" data-detail="'+pos+'">'+escapeHTML(text(row[k]??null))+'</button>':'<code>'+escapeHTML(text(row[k]??null))+'</code>')+'</td>').join('')+'</tr>').join('')+'</tbody></table>';byId('tableWrap').querySelectorAll('[data-sort]').forEach(el=>{const action=()=>{const k=el.dataset.sort;descending=sortKey===k?!descending:false;sortKey=k;renderTable();};el.onclick=action;el.onkeydown=e=>{if(e.key==='Enter')action();};});byId('tableWrap').querySelectorAll('[data-detail]').forEach(el=>el.onclick=()=>{selectedSource=null;byId('downloadSource').classList.add('hidden');byId('detail').textContent=JSON.stringify(currentRows[+el.dataset.detail].row,null,2);});byId('tableWrap').querySelectorAll('[data-select]').forEach(el=>el.onchange=()=>{el.checked?selected.add(el.dataset.select):selected.delete(el.dataset.select);});}
function chooseTable(name,query='',column='',exact=false) {table=name;sortKey='';descending=false;byId('search').value=query;byId('matchMode').value=exact?'exact':'contains';byId('column').innerHTML='<option value="">Every column</option>'+columnsFor(table).map(k=>'<option value="'+escapeHTML(k)+'">'+escapeHTML(k)+'</option>').join('');byId('column').value=column;document.querySelectorAll('[data-table]').forEach(b=>b.classList.toggle('selected',b.dataset.table===table));renderTable();}
function navigateCase() {if(DATA.view!=='linked')return;const task=F.tasks.find(t=>t.task_id===byId('caseSelect').value);byId('navTitle').textContent=task.contribution_id+' → '+task.task_id+' · '+task.dyad_id;const routes=[['Contribution','tasks',task.contribution_id,'contribution_id'],['Task','tasks',task.task_id,'task_id'],['Versions','versions',task.task_id,'task_id'],['Intervals','intervals',task.task_id,'allocations'],['Decisions','acceptance_decisions',task.task_id,'task_id'],['Dyad','dyads',task.dyad_id,'dyad_id']];byId('navButtons').replaceChildren();routes.forEach(([label,name,query,column])=>{const b=document.createElement('button');b.textContent=label;b.dataset.route=name;b.onclick=()=>chooseTable(name,query,column,true);byId('navButtons').append(b);});byId('navVersions').replaceChildren();F.versions.filter(v=>v.task_id===task.task_id).forEach(version=>{const group=document.createElement('div');group.className='row';const label=document.createElement('span');label.className='small';label.textContent=version.version_id;group.append(label);[['Record','versions','version_id'],['Intervals','intervals','version_ids'],['Decisions','acceptance_decisions','version_id']].forEach(([label,name,column])=>{const b=document.createElement('button');b.textContent=label;b.dataset.versionRoute=version.version_id+':'+name;b.onclick=()=>chooseTable(name,version.version_id,column,true);group.append(b);});byId('navVersions').append(group);});}
function calculator(expression) {if(!expression.trim()||!/^[0-9eE+\-*/().\s]+$/.test(expression))throw Error('Use numbers and arithmetic operators only.');const result=Function('"use strict";return ('+expression+')')();if(!Number.isFinite(result))throw Error('Result is not finite.');return result;}
function parseResponse(raw) {let errors=[];const parseNonnegative=(s,label)=>{if(s.trim()==='')return null;const n=Number(s);if(!Number.isFinite(n)||n<0||!Number.isInteger(n)){errors.push(label+' must be a nonnegative integer.');return null;}return n;};const parseTotals=(s,label)=>{if(!s.trim())return null;try{const obj=JSON.parse(s);if(!obj||Array.isArray(obj)||typeof obj!=='object'||Object.values(obj).some(v=>typeof v!=='number'||v<0||!Number.isInteger(v)))throw Error();return obj;}catch(e){errors.push(label+' must be an object of nonnegative integer durations.');return null;}};const labor=parseNonnegative(raw.labor,'Labor'),acceptance=['0','1'].includes(raw.accepted)?Number(raw.accepted):null,version=raw.version.trim()||null;if(raw.accepted!==''&&acceptance===null)errors.push('Accepted output must be 0 or 1.');return {labor_ms:labor,accepted_output:acceptance,accepted_version_id:version,stage_ms:parseTotals(raw.stage,'Stage totals'),role_ms:parseTotals(raw.role,'Role totals'),evidence_ids:raw.evidence.split(',').map(s=>s.trim()).filter(Boolean),notes:raw.notes,raw_response:copy(raw),missing_flags:{labor:raw.labor.trim()==='',acceptance:acceptance===null,accepted_version:acceptance===1&&version===null},validation_errors:errors};}
function elapsed() {return active?Math.max(0,performance.now()-active.monotonic_start):0;}
function finalize(status) {if(!active)return;const ms=Math.min(DATA.case_cap_ms,Math.round(elapsed()));if(status==='completed'&&elapsed()>=DATA.case_cap_ms)status='timed_out';const raw=status==='timed_out'?active.last_valid_draft:snapshot();const response=parseResponse(raw);if(status==='completed'&&response.validation_errors.length){byId('formMessage').textContent=response.validation_errors.join(' ');return;}saved.push({auditor_id:active.auditor_id,arm:DATA.view,case_id:active.case_id,record_kind:DATA.record_kind,canonical_sha256:DATA.canonical_sha256,started_utc:active.started_utc,finished_utc:new Date().toISOString(),elapsed_ms:ms,cap_ms:DATA.case_cap_ms,status,completed:status==='completed',timed_out:status==='timed_out',...response});active=null;byId('responseFields').disabled=true;byId('caseSelect').disabled=false;byId('auditor').disabled=false;byId('start').disabled=false;byId('sessionStatus').textContent=status==='timed_out'?'Time cap reached; latest in-time draft saved.':'Response saved.';byId('savedCount').textContent=saved.length+' saved response'+(saved.length===1?'':'s');byId('formMessage').textContent=response.validation_errors.join(' ');}
function tick() {if(!active)return;const left=Math.max(0,DATA.case_cap_ms-elapsed());byId('timer').textContent=String(Math.floor(Math.ceil(left/1000)/60)).padStart(2,'0')+':'+String(Math.ceil(left/1000)%60).padStart(2,'0');if(elapsed()>=DATA.case_cap_ms)finalize('timed_out');}
function startCase() {const auditor=byId('auditor').value.trim(),case_id=byId('caseSelect').value;if(!auditor){byId('formMessage').textContent='Enter an auditor ID.';return;}if(saved.some(r=>r.case_id===case_id&&r.auditor_id===auditor)){byId('formMessage').textContent='This case already has a saved response for this auditor.';return;}responseIds.forEach(id=>byId(id).value='');active={auditor_id:auditor,case_id,started_utc:new Date().toISOString(),monotonic_start:performance.now(),last_valid_draft:snapshot()};byId('responseFields').disabled=false;byId('caseSelect').disabled=true;byId('auditor').disabled=true;byId('start').disabled=true;byId('sessionStatus').textContent='Case running';byId('formMessage').textContent='';tick();}
function exportObject() {if(active&&elapsed()>=DATA.case_cap_ms)finalize('timed_out');return {schema_version:'P14-AUDIT-RESPONSES/0.1',record_kind:DATA.record_kind,prototype:true,assigned_view:DATA.view,canonical_sha256:DATA.canonical_sha256,exported_utc:new Date().toISOString(),contains_independent_reference_answers:false,case_responses:copy(saved),active_case_unsubmitted:active?{auditor_id:active.auditor_id,arm:DATA.view,case_id:active.case_id,status:'in_progress',started_utc:active.started_utc,elapsed_ms:Math.min(DATA.case_cap_ms,Math.round(elapsed())),cap_ms:DATA.case_cap_ms,...parseResponse(active.last_valid_draft)}:null};}
byId('formatTitle').textContent=DATA.view==='linked'?'Contribution-linked view':'Conventional complete-record view';byId('recordLabel').textContent=F.record_id+' · time unit: milliseconds';byId('tabs').innerHTML=TABLES.map(t=>'<button data-table="'+t+'">'+t.replaceAll('_',' ')+'</button>').join('');document.querySelectorAll('[data-table]').forEach(b=>b.onclick=()=>chooseTable(b.dataset.table));byId('caseSelect').innerHTML=F.tasks.map(t=>'<option value="'+escapeHTML(t.task_id)+'">'+escapeHTML(t.task_id)+' · '+escapeHTML(t.contribution_id)+'</option>').join('');byId('caseSelect').onchange=navigateCase;if(DATA.view==='linked')byId('linkedPanel').classList.remove('hidden');navigateCase();byId('search').oninput=renderTable;byId('column').onchange=renderTable;byId('matchMode').onchange=renderTable;byId('clearFilter').onclick=()=>{byId('search').value='';byId('column').value='';byId('matchMode').value='contains';renderTable();};byId('sumSelected').onclick=()=>{const rows=F.intervals.filter(i=>selected.has(i.interval_id));byId('sumResult').textContent=rows.reduce((s,i)=>s+i.end_ms-i.start_ms,0)+' ms · '+rows.length+' selected';};byId('sources').replaceChildren();DATA.source_files.forEach(source=>{const b=document.createElement('button');b.textContent=source.source_id+' · '+source.name;b.onclick=()=>showSource(source);byId('sources').append(b);});byId('downloadSource').onclick=()=>{if(selectedSource)download(selectedSource.name,sourceBytes(selectedSource),selectedSource.mime);};byId('downloadFacts').onclick=()=>download(F.record_id+'_audit_facts.json',JSON.stringify(F,null,2));byId('showValidation').onclick=()=>{selectedSource=null;byId('downloadSource').classList.add('hidden');byId('detail').textContent=JSON.stringify(DATA.validation,null,2);};byId('calculate').onclick=()=>{try{byId('calcResult').textContent=String(calculator(byId('expression').value));}catch(e){byId('calcResult').textContent=e.message;}};byId('start').onclick=startCase;byId('submit').onclick=()=>finalize('completed');responseIds.forEach(id=>byId(id).addEventListener('input',()=>{if(!active)return;if(elapsed()<DATA.case_cap_ms)active.last_valid_draft=snapshot();else finalize('timed_out');}));byId('exportResponses').onclick=()=>download('P14_'+DATA.view+'_constructed_responses.json',JSON.stringify(exportObject(),null,2));chooseTable('tasks');setInterval(tick,200);
// Read-only export hooks used by the technical receipt, never reference answers.
window.P14Audit={facts:()=>copy(F),exportResponses:exportObject,calculator};
"""


def build(record, evidence_root, output_dir, withheld_ids=()):
    common = prepare(record, evidence_root, withheld_ids)
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = []
    for view in ["conventional", "linked"]:
        data = dict(common, view=view)
        payload = json.dumps(data, ensure_ascii=False, sort_keys=True).replace("<", "\\u003c")
        html = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>P14 audit prototype - '+view+'</title><style>'+STYLE+'</style></head><body>'+BODY+'<script id="audit-data" type="application/json">'+payload+'</script><script>const DATA=JSON.parse(document.getElementById("audit-data").textContent);\n'+SCRIPT+'</script></body></html>'
        path = output_dir / (view + '.html')
        path.write_text(html)
        outputs.append({"view":view,"file":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
    receipt = {"record_kind":common["record_kind"],"prototype_schema":common["prototype_schema"],
               "common_payload_sha256":digest(common),"canonical_sha256":common["canonical_sha256"],
               "raw_input_sha256":common["validation"]["source_record_sha256"],
               "source_files":[{k:s[k] for k in ["source_id","name","sha256"]} for s in common["source_files"]],
               "withheld_fields":common["withheld_fields"],"withheld_source_ids":common["withheld_source_ids"],
               "source_record_unchanged":True,"precomputed_reference_answers_embedded":False,
               "normalization_equal":True,"outputs":outputs,"human_observations":0,
               "generator_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    (output_dir/'BUILD_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    return receipt


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("record",type=Path);p.add_argument("--evidence-root",type=Path,required=True)
    p.add_argument("--output-dir",type=Path,required=True);p.add_argument("--withhold-source-id",action='append',default=[])
    args=p.parse_args();print(json.dumps(build(args.record,args.evidence_root,args.output_dir,args.withhold_source_id),indent=2))

if __name__=='__main__':main()
