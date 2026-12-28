import { useEffect, useState } from 'react'
import { api } from './types'

type Row = {
  kind:string; record_id:string; set_id:string; investigation_id:string;
  id?:string; version?:string; hypothesis_id?:string; hypothesis_version_id?:string;
  hypothesis_type?:string; statement?:string; scope?:string[]; pair?:string[];
  evidence_id?:string; relationship?:string; explanation?:string; status?:string;
  outcome?:string; reason?:string; left?:string; right?:string; classification?:string;
  expected_observation?:string; falsification_condition?:string; direction?:string;
  evidence_ids?:string[]; actual?:Record<string,unknown>[]; nodes?:{id:string;role:string}[];
  edges?:{source:string;target:string;semantics:string}[]; previous_version?:string; new_version?:string;
  shared?:Record<string,string[]>; basis?:string;
}
type SetData = {set_id:string; investigation_id:string; objective:{title:string;scientific_question:string};
  policy_version:string; created_at:string; records:Row[];freshness?:{status:string;obsolete_evidence:string[]}}
type Scenario = {title:string; available:boolean; reason?:string}
type RunState = {status:string}
type Navigate = (section:string,id?:string)=>void

const tabs=['Hypotheses','Evidence matrix','Predictions','Independence','Uncertainty','Causal assumptions','Abstention','Evolution'] as const
type Tab = typeof tabs[number]
const label=(s:string)=>s.toLowerCase().replace(/_/g,' ')

function CausalDiagram({row}:{row:Row}) {
  const nodes=row.nodes||[], edges=row.edges||[]
  const positions=new Map(nodes.map((n,i)=>[n.id,n.role.includes('unobserved')?
    {x:270,y:30}:{x:150+(i%2)*240,y:115}]))
  const height=150
  return <svg className="reason-diagram" viewBox={'0 0 540 '+height} role="img" aria-label="Proposed causal influences">
    <defs><marker id="reason-arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
      <path d="M0 0 L7 3 L0 6 Z" fill="#397875"/></marker></defs>
    {edges.map((e,i)=>{const a=positions.get(e.source),b=positions.get(e.target);return a&&b?
      <line key={i} x1={a.x} y1={a.y+18} x2={b.x} y2={b.y-18} stroke="#397875"
        strokeWidth="2" markerEnd="url(#reason-arrow)"><title>{e.semantics}</title></line>:null})}
    {nodes.map(n=>{const p=positions.get(n.id)!;return <g key={n.id}>
      <rect x={p.x-80} y={p.y-18} width="160" height="36" rx="4"
        fill={n.role.includes('unobserved')?'#f1ead8':'#e1eee7'} stroke="#6a8881"/>
      <text x={p.x} y={p.y-2} textAnchor="middle" fontSize="11">{n.id}</text>
      <text x={p.x} y={p.y+11} textAnchor="middle" fontSize="10">{n.role}</text></g>})}
  </svg>
}

function Details({row,onNavigate}:{row:Row;onNavigate:Navigate}) {
  const fields=row as unknown as Record<string,unknown>
  return <div className="reason-detail">
    <div className="eyebrow">PERSISTED {label(row.kind)}</div>
    <h3>{label(row.relationship||row.status||row.classification||row.kind)}</h3>
    {row.explanation&&<p>{row.explanation}</p>}
    {row.reason&&<p>{row.reason}</p>}
    {row.kind==='prediction'&&<dl className="reason-dimensions">
      <div><dt>Expected observation</dt><dd>{row.expected_observation}</dd></div>
      <div><dt>Falsification condition</dt><dd>{row.falsification_condition}</dd></div>
      <div><dt>Observed values</dt><dd><pre>{JSON.stringify(row.actual||[],null,2)}</pre></dd></div>
      <div><dt>Evaluation</dt><dd>{label(row.status||'unobserved')}</dd></div>
    </dl>}
    {row.kind==='causal'&&<CausalDiagram row={row}/>}
    {row.kind==='dependence'&&<div className="reason-ancestry">
      <div>Evidence {row.left}<br/>Evidence {row.right}</div>
      <div><strong>Shared ancestry</strong>{Object.entries(row.shared||{}).map(([k,v])=>
        <p key={k}>{label(k)} · {v.length?v.join(', '):'No recorded overlap'}</p>)}</div>
      <p>{row.basis}</p></div>}
    {row.kind==='uncertainty'&&<dl className="reason-dimensions">
      {['measurement','statistical','model','independence','scope','causal','posterior','calibration'].map(k=>
        <div key={k}><dt>{label(k)}</dt><dd>{typeof fields[k]==='string'?String(fields[k]):
          <pre>{JSON.stringify(fields[k],null,2)}</pre>}</dd></div>)}</dl>}
    {row.evidence_id&&<button onClick={()=>onNavigate('Scientific Evidence',row.evidence_id)}>Inspect evidence →</button>}
    <details open><summary>Record, scope and provenance</summary><pre>{JSON.stringify(row,null,2)}</pre></details>
  </div>
}

export function ScientificReasoningLab({focus,onNavigate}:{focus?:string;onNavigate:Navigate}) {
  const [sets,setSets]=useState<SetData[]>([])
  const [scenarios,setScenarios]=useState<Record<string,Scenario>>({})
  const [selected,setSelected]=useState('')
  const [tab,setTab]=useState<Tab>('Hypotheses')
  const [hyp,setHyp]=useState('')
  const [detail,setDetail]=useState<Row|null>(null)
  const [running,setRunning]=useState('')
  const [error,setError]=useState('')
  const [revision,setRevision]=useState(0)
  const [checked,setChecked]=useState<string[]>([])
  useEffect(()=>{
    let live=true
    Promise.all([api<SetData[]>('/reasoning/hypothesis-sets'),api<Record<string,Scenario>>('/reasoning/scenarios')])
      .then(([s,c])=>{if(!live)return;setSets(s);setScenarios(c);
        if(focus){const match=s.find(x=>x.investigation_id===focus||x.set_id===focus||
          x.records.some(r=>r.evidence_id===focus||r.id===focus||r.version===focus));
          if(match){setSelected(match.set_id);const row=match.records.find(r=>r.kind==='assessment'&&r.evidence_id===focus);
            if(row){setTab('Evidence matrix');setDetail(row)}}}})
      .catch(e=>{if(live)setError(String(e))})
    return ()=>{live=false}
  },[focus,revision])
  useEffect(()=>{
    if(!running)return
    let live=true
    const timer=setInterval(()=>{api<RunState>('/investigations/'+running+'/status').then(r=>{
      if(!live)return
      if(['COMPLETED','COMPLETED_WITH_WARNINGS','BLOCKED','FAILED','CANCELLED'].includes(r.status)){
        setRunning('');setRevision(v=>v+1)
        if(r.status==='FAILED'||r.status==='BLOCKED')setError('Investigation ended with status '+r.status)
        else setSelected('run:'+running)
      }
    }).catch(e=>{if(live){setError(String(e));setRunning('')}})},1000)
    return ()=>{live=false;clearInterval(timer)}
  },[running])
  async function start(key:string){
    setError('')
    try {const r=await api<{investigation_id:string}>('/reasoning/scenarios/'+key+'/start',{method:'POST'});setRunning(r.investigation_id)}
    catch(e){setError(String(e))}
  }
  const active=sets.find(s=>s.set_id===selected||'run:'+s.investigation_id===selected)||sets[0]
  const rows=active?.records||[]
  const hypotheses=(()=>{
    const map=new Map<string,Row>()
    for(const r of rows)if(r.kind==='hypothesis'&&r.id)map.set(r.id,r)
    return [...map.values()]
  })()
  const current=hypotheses.find(h=>h.id===hyp)||hypotheses[0]
  const assessments=rows.filter(r=>r.kind==='assessment')
  const evidence=[...new Set(assessments.map(a=>a.evidence_id).filter((v):v is string=>!!v))]
  const currentRows=rows.filter(r=>r.hypothesis_id===current?.id)
  function changeTab(t:Tab){setTab(t);setDetail(null)}
  function chooseSet(id:string){setSelected(id);setHyp('');setDetail(null);setChecked([])}
  function chooseHyp(id:string){setHyp(id);setDetail(null)}
  const kind:Partial<Record<Tab,string>>={'Predictions':'prediction','Independence':'dependence',
    'Uncertainty':'uncertainty','Causal assumptions':'causal','Abstention':'abstention'}
  return <>
    <section className="panel"><div className="panel-head"><div><div className="eyebrow">SCIENTIFIC REASONING</div>
      <h2>Reasoning workspace</h2></div></div>
      <p>Compare explanations using recorded evidence, uncertainty and scientific assumptions.</p>
      <div className="inv-scenarios">{Object.entries(scenarios).sort(([a],[b])=>a.localeCompare(b)).map(([key,s])=>
        <article key={key}><div className="eyebrow">REFERENCE {key}</div><h3>{s.title}</h3>
          <button disabled={!s.available||!!running} onClick={()=>start(key)}>Run investigation →</button>
          {s.reason&&<small>{s.reason}</small>}</article>)}</div>
      {running&&<p role="status">Investigation running · {running}</p>}
      {error&&<p role="alert" className="reason-error">{error}</p>}
    </section>
    <section className="panel">
      <div className="panel-head"><div><div className="eyebrow">PERSISTED INVESTIGATIONS</div><h2>Hypothesis sets</h2></div></div>
      {!sets.length?<p>No reasoning sets yet. Start a reference investigation or complete an Investigator run.</p>:<>
        <label className="reason-select">Investigation<select value={active?.set_id||''} onChange={e=>chooseSet(e.target.value)}>
          {sets.map(s=><option key={s.set_id} value={s.set_id}>{s.objective.title} · {s.set_id.slice(-8)}</option>)}
        </select></label>
        <h3>{active?.objective.scientific_question}</h3>
        <div className="reason-meta">{active?.policy_version} · {hypotheses.length} hypotheses · {evidence.length} evidence items</div>
        {active?.freshness?.status==='REQUIRES_REASSESSMENT'&&<p role="alert" className="reason-error">
          Evidence is obsolete. Reassessment is required.</p>}
        <div className="inv-tabs reason-tabs">{tabs.map(t=><button key={t} className={tab===t?'chosen':''} onClick={()=>changeTab(t)}>{t}</button>)}</div>
        {tab==='Hypotheses'&&<>
          <div className="reason-compare">{hypotheses.map(h=><article key={h.id} className={current?.id===h.id?'selected':''}>
            <label><input type="checkbox" checked={checked.includes(h.id||'')} onChange={e=>setChecked(e.target.checked?
              [...checked,h.id||'']:checked.filter(x=>x!==h.id))}/> Compare</label>
            <button onClick={()=>chooseHyp(h.id||'')}>{label(h.hypothesis_type||'hypothesis')}</button>
            <p>{h.statement}</p><small>{h.scope?.join(' · ')}</small></article>)}</div>
          {!!checked.length&&<div className="table-wrap"><table><thead><tr><th>Hypothesis</th><th>Scope</th><th>Assessment</th></tr></thead>
            <tbody>{hypotheses.filter(h=>checked.includes(h.id||'')).map(h=><tr key={h.id}><td>{h.statement}</td>
              <td>{h.scope?.join(', ')}</td><td>{assessments.filter(a=>a.hypothesis_version_id===h.version)
                .map(a=>label(a.relationship||'')).join(' · ')}</td></tr>)}</tbody></table></div>}
          {current&&<div className="reason-detail"><h3>{current.statement}</h3><p>{current.version}</p>
            {currentRows.filter(r=>r.kind==='assessment').map(r=><button key={r.record_id} onClick={()=>setDetail(r)}>
              {label(r.relationship||'')} · {r.evidence_id?.slice(-8)}</button>)}</div>}
        </>}
        {tab==='Evidence matrix'&&<div className="table-wrap"><table className="reason-matrix"><thead><tr><th>Hypothesis</th>
          {evidence.map(e=><th key={e}>{e.slice(-8)}</th>)}</tr></thead><tbody>
          {hypotheses.map(h=><tr key={h.id}><th>{label(h.hypothesis_type||'')}</th>{evidence.map(e=>{
            const a=assessments.find(x=>x.hypothesis_version_id===h.version&&x.evidence_id===e)
            return <td key={e}>{a?<button className={'reason-cell '+(a.relationship||'').toLowerCase()}
              onClick={()=>setDetail(a)}>{label(a.relationship||'')}</button>:'—'}</td>})}</tr>)}</tbody></table></div>}
        {kind[tab]&&<>
          {['Predictions','Uncertainty','Causal assumptions'].includes(tab)&&<label className="reason-select">Hypothesis
            <select value={current?.id||''} onChange={e=>chooseHyp(e.target.value)}>
              {hypotheses.map(h=><option key={h.id} value={h.id}>{label(h.hypothesis_type||'')} · {h.id?.slice(-6)}</option>)}
            </select></label>}
          {(tab==='Independence'?rows:tab==='Abstention'?rows:currentRows).filter(r=>r.kind===kind[tab]).map(r=>
            <article className="reason-row" key={r.record_id}><button onClick={()=>setDetail(r)}>
              {r.expected_observation||r.reason||r.classification||label(r.kind)}</button>
              {r.status&&<span className="badge">{label(r.status)}</span>}
              {tab==='Causal assumptions'&&r.edges?.map(e=><p key={e.source+e.target}>
                {e.source} → {e.target} · {e.semantics}</p>)}
            </article>)}
        </>}
        {tab==='Evolution'&&rows.filter(r=>r.kind==='revision'||r.kind==='reassessment'||r.kind==='hypothesis').map(r=>
          <article className="reason-row" key={r.record_id}><button onClick={()=>setDetail(r)}>
            {r.reason||r.statement||label(r.kind)}</button><small>{r.previous_version||r.version} {r.new_version?'→ '+r.new_version:''}</small>
          </article>)}
        {detail?.kind==='revision'&&<div className="reason-compare">{[detail.previous_version,detail.new_version].map((v,i)=>
          <article key={v}><div className="eyebrow">{i?'SUCCESSOR':'PREVIOUS'} VERSION</div>
            <p>{rows.find(r=>r.kind==='hypothesis'&&r.version===v)?.statement||v}</p></article>)}</div>}
        {detail&&<Details row={detail} onNavigate={onNavigate}/>}
      </>}
    </section>
  </>
}
