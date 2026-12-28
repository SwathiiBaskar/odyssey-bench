import { useCallback, useEffect, useState } from 'react'
import { api } from './types'

type Investigation={investigation_id:string;status:string;objective?:{title?:string}}
type Metric={metric_id:string;status:string;value:number|null;units:string;evaluation_source:string;sample_count:number|null;formula:string|null;details:Record<string,unknown>}
type Evaluation={evaluation_id:string;investigation_id:string;evaluation_status:string;scenario_id:string|null;metric_results:Metric[];warnings:string[]}
type Truth={scenario_family:string;identifiable:boolean;scenario_hypothesis_labels:string[];known_biological_events:unknown[];known_acquisition_events:unknown[]}
export function EvaluationLab(){
 const [runs,setRuns]=useState<Investigation[]>([]),[evaluations,setEvaluations]=useState<Evaluation[]>([]),[rid,setRid]=useState(''),[current,setCurrent]=useState<Evaluation|null>(null)
 const [truth,setTruth]=useState<Truth|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('')
 const refresh=useCallback(async()=>{const [r,e]=await Promise.all([api<Investigation[]>('/investigations'),api<Evaluation[]>('/evaluation/runs')]);setRuns(r);setEvaluations(e);if(!rid){const eligible=r.find(x=>['COMPLETED','COMPLETED_WITH_WARNINGS','BLOCKED','FAILED','CANCELLED'].includes(x.status));if(eligible)setRid(eligible.investigation_id)}},[rid])
 useEffect(()=>{refresh().catch(e=>setError(String(e)))},[refresh])
 async function evaluate(){if(!rid)return;setBusy(true);setError('');setTruth(null);try{const e=await api<Evaluation>(`/evaluation/investigations/${rid}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({agent_id:'reference-investigator',agent_version:'1.0.0'})});setCurrent(e);await refresh()}catch(e){setError(String(e))}finally{setBusy(false)}}
 async function reveal(){if(!current)return;try{setTruth(await api<Truth>(`/evaluation/runs/${current.evaluation_id}/truth`))}catch(e){setError(String(e))}}
 const selectedRun=runs.find(x=>x.investigation_id===rid)
 const latest=current||evaluations.find(x=>x.investigation_id===rid)||null
 return <div className="eval-lab">
  <section className="panel"><div className="panel-head"><div><div className="eyebrow">INDEPENDENT ORACLE</div><h2>Evaluate a frozen investigation</h2></div></div>
   <div className="eval-toolbar"><label>Investigation<select value={rid} onChange={e=>{setRid(e.target.value);setCurrent(null);setTruth(null)}}><option value="">Select completed run</option>{runs.map(r=><option key={r.investigation_id} value={r.investigation_id}>{r.objective?.title||r.investigation_id} · {r.status}</option>)}</select></label>
    <button className="primary" disabled={busy||!selectedRun||!['COMPLETED','COMPLETED_WITH_WARNINGS','BLOCKED','FAILED','CANCELLED'].includes(selectedRun.status)} onClick={evaluate}>{busy?'Evaluating…':'Run independent evaluation'}</button>
    {latest&&<button onClick={reveal}>Reveal sealed scenario summary</button>}
   </div>{error&&<div className="notice error">{error}</div>}
   {latest&&<div className="eval-summary"><span><b>Evaluation</b> {latest.evaluation_id}</span><span><b>Status</b> {latest.evaluation_status}</span><span><b>Oracle source</b> {latest.scenario_id?'Synthetic sealed truth linked':'Real-reference checks only'}</span>
    <div className="button-row">{['json','markdown','csv','html'].map(f=><a className="inv-link" key={f} href={`/api/evaluation/runs/${latest.evaluation_id}/report/export?format=${f}`} target="_blank" rel="noreferrer">Export {f.toUpperCase()}</a>)}</div></div>}
  </section>
  {latest&&<><div className="metrics eval-metrics"><div><small>Metrics recorded</small><strong>{latest.metric_results.length}</strong><span>Each metric includes source and status</span></div><div><small>Not evaluable / unavailable</small><strong>{latest.metric_results.filter(x=>x.status!=='AVAILABLE').length}</strong><span>No inferred truth or fabricated probabilities</span></div><div><small>Scenario</small><strong>{latest.scenario_id?'Synthetic':'Real data'}</strong><span>{latest.scenario_id||'Truth not available'}</span></div></div>
   <section className="panel"><div className="panel-head"><div><div className="eyebrow">METRIC DETAIL</div><h2>Scientific and operational results</h2></div></div><div className="table-wrap"><table><thead><tr><th>Metric</th><th>Status</th><th>Value</th><th>Source</th><th>Samples</th></tr></thead><tbody>{latest.metric_results.map(m=><tr key={m.metric_id}><td><strong>{m.metric_id}</strong><small>{m.formula}</small></td><td><span className={'badge '+(m.status==='AVAILABLE'?'teal':'amber')}>{m.status}</span></td><td>{m.value===null?'—':typeof m.value==='number'?m.value.toFixed(4):String(m.value)} {m.units}</td><td>{m.evaluation_source}</td><td>{m.sample_count??'—'}</td></tr>)}</tbody></table></div>
    {latest.warnings.map(w=><p className="active-rationale" key={w}>{w}</p>)}
   </section>{truth&&<section className="panel"><div className="eyebrow">SEALED TRUTH · REVEALED AFTER EVALUATION</div><h2>{truth.scenario_family}</h2><p>Identifiable: {String(truth.identifiable)} · Labels: {truth.scenario_hypothesis_labels.join(', ')||'none'}</p><p>Biological events: {truth.known_biological_events.length} · Acquisition events: {truth.known_acquisition_events.length}</p></section>}</>}
  {!latest&&<section className="panel"><h2>Evaluation history</h2>{evaluations.length?evaluations.map(e=><button className="list-item" key={e.evaluation_id} onClick={()=>{setRid(e.investigation_id);setCurrent(e)}}>{e.evaluation_id} · {e.evaluation_status}</button>):<p>No evaluations recorded yet.</p>}</section>}
 </div>
}
