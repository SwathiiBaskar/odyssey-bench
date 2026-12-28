import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { api } from './types'

type Node = {node_id:string; node_type:string; title:string; origin:string; status:string; version?:string; metadata:Record<string,unknown>; canonical_reference:Record<string,unknown>}
type Edge = {edge_id:string; source:string; target:string; relation:string; reason:string}
type Knowledge = {root:Node; current:Node}
type GraphData = {nodes:Node[]; edges:Edge[]}
type Trace = {nodes:Node[]; paths:Record<string,unknown[]>}
type Summary = {nodes:Record<string,number>; edges:Record<string,number>}
type Impact = {source:string; preview_token:string; affected:{node_id:string; type:string; previous:string; new:string; path:unknown[]}[]}
type Queue = {queue_id:string; node_id:string; status:string; reason:string}
const post = <T,>(path:string, data:unknown) => api<T>(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
const enc = encodeURIComponent
const pretty = (s:string) => s.replaceAll('_',' ')
function useLoad<T>(path:string|null, revision:number) {
  const [data,setData]=useState<T|null>(null), [error,setError]=useState('')
  useEffect(()=>{let live=true;setData(null);setError('');if(path)api<T>(path).then(x=>{if(live)setData(x)}).catch(e=>{if(live)setError(String(e))});return()=>{live=false}},[path,revision])
  return {data,error}
}
function Box({title,children}:{title:string;children:ReactNode}) {return <section className="panel"><div className="panel-head"><div><div className="eyebrow">SCIENTIFIC EVIDENCE</div><h2>{title}</h2></div></div>{children}</section>}
function Json({value}:{value:unknown}) {return <pre className="eg-json">{JSON.stringify(value,null,2)}</pre>}
function Notice({error}:{error:string}) {return error?<div className="state error" role="alert">{error}</div>:null}
function NodePicker({nodes,value,onChange,label='Scientific object'}:{nodes:Node[];value:string;onChange:(v:string)=>void;label?:string}) {
  return <label>{label}<select value={value} onChange={e=>onChange(e.target.value)}><option value="">Select an object</option>{nodes.map(n=><option key={n.node_id} value={n.node_id}>{n.title} · {n.status}</option>)}</select></label>
}
function Inspector({node,onFocus}:{node:Node|undefined;onFocus:(id:string)=>void}) {
  const [resolution,setResolution]=useState<unknown>(null)
  const [resolveError,setResolveError]=useState('')
  useEffect(()=>{setResolution(null);setResolveError('')},[node?.node_id])
  if(!node)return <p>Select an object to inspect its recorded metadata.</p>
  return <><div className="eg-tags"><span className="badge teal">{pretty(node.node_type)}</span><span className="badge">{node.status}</span></div>
    <h3>{node.title}</h3><p className="eg-muted">{node.origin} · {node.node_id}</p>
    <div className="eg-controls"><button onClick={()=>onFocus(node.node_id)}>Explore provenance →</button>
      <button onClick={async()=>{try{setResolution(await api('/evidence-graph/resolve/'+node.node_id))}catch(e){setResolveError(String(e))}}}>Resolve reference</button></div>
    {resolution!=null&&<Json value={resolution}/>}<Notice error={resolveError}/>
    <details open><summary>Source and configuration</summary><Json value={node.canonical_reference}/><Json value={node.metadata}/></details></>
}
function GraphView({summary,revision,focus,onFocus,onTrace}:{summary:Summary|null;revision:number;focus:string;onFocus:(id:string)=>void;onTrace:(id:string)=>void}) {
  const [type,setType]=useState(''),[search,setSearch]=useState(''),[depth,setDepth]=useState(1),[rel,setRel]=useState(''),[selected,setSelected]=useState(''),[zoom,setZoom]=useState(1),[pan,setPan]=useState([0,0])
  const [page,setPage]=useState(0)
  useEffect(()=>setSelected(focus),[focus])
  const list=useLoad<Node[]>(summary?'/evidence-graph/nodes?limit=100&offset='+page*100+(type?'&type='+enc(type):'')+'&search='+enc(search):null,revision)
  const graph=useLoad<GraphData>(focus?'/evidence-graph/neighborhood/'+focus+'?depth='+depth:null,revision)
  const picked=graph.data?.nodes.find(n=>n.node_id===selected)||graph.data?.nodes.find(n=>n.node_id===focus)
  const nodes=graph.data?.nodes||[]
  const visible=graph.data?.edges.filter(e=>!rel||e.relation===rel)||[]
  const center=nodes.find(n=>n.node_id===focus)
  const others=nodes.filter(n=>n.node_id!==focus)
  const positions:Record<string,[number,number]>={}
  if(center)positions[center.node_id]=[400,235]
  others.forEach((n,i)=>{const ring=Math.floor(i/18), count=Math.min(18,others.length-ring*18), a=2*Math.PI*(i%18)/count-Math.PI/2, r=135+ring*36;positions[n.node_id]=[400+Math.cos(a)*Math.min(350,r*2.2),235+Math.sin(a)*Math.min(205,r*1.25)]})
  const color=(t:string)=>t==='CONTRADICTS'?'#df806b':t==='SUPPORTS'?'#49c5ae':t==='QUALIFIES'?'#dfb66c':'#778fa6'
  return <><div className="filters"><label>Node type<select value={type} onChange={e=>{setType(e.target.value);setPage(0)}}><option value="">All types</option>{Object.keys(summary?.nodes||{}).sort().map(t=><option key={t} value={t}>{pretty(t)}</option>)}</select></label>
    <label>Search objects<input value={search} onChange={e=>{setSearch(e.target.value);setPage(0)}} placeholder="Title or ID"/></label>
    <label>Relationship<select value={rel} onChange={e=>setRel(e.target.value)}><option value="">All relationships</option>{Object.keys(summary?.edges||{}).sort().map(r=><option key={r}>{r}</option>)}</select></label>
    <label>Depth<select value={depth} onChange={e=>setDepth(+e.target.value)}>{[1,2,3].map(d=><option key={d}>{d}</option>)}</select></label></div>
    <div className="eg-layout"><Box title="Object catalogue"><Notice error={list.error}/><div className="eg-scroll">{list.data?.map(n=><button key={n.node_id} className={'list-item '+(focus===n.node_id?'chosen':'')} onClick={()=>{onFocus(n.node_id);setSelected(n.node_id)}}><strong>{n.title}</strong><small>{pretty(n.node_type)} · {n.status}</small></button>)}{list.data?.length===0&&<p>No matching objects.</p>}</div>
      <div className="eg-controls"><button disabled={!page} onClick={()=>setPage(p=>p-1)}>Previous</button><span>{page+1}</span><button disabled={list.data?.length!==100} onClick={()=>setPage(p=>p+1)}>Next</button></div></Box>
    <Box title="Relationship graph"><div className="eg-controls"><label>Zoom<input type="range" min=".7" max="2" step=".1" value={zoom} onChange={e=>setZoom(+e.target.value)}/></label><button onClick={()=>{setZoom(1);setPan([0,0])}}>Reset view</button></div>
      <Notice error={graph.error}/><svg className="eg-graph" viewBox="0 0 800 470" onPointerDown={e=>{if(e.target===e.currentTarget)e.currentTarget.setPointerCapture(e.pointerId)}} onPointerMove={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId))setPan(p=>[p[0]+e.movementX,p[1]+e.movementY])}} onPointerUp={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId))e.currentTarget.releasePointerCapture(e.pointerId)}}>
        <defs><marker id="eg-arrow" markerWidth="7" markerHeight="7" refX="8" refY="3" orient="auto"><path d="M0 0 L0 6 L9 3 Z" fill="#8096aa"/></marker></defs>
        <g transform={`translate(${400+pan[0]} ${235+pan[1]}) scale(${zoom}) translate(-400 -235)`}>
        {visible.map(e=>{const a=positions[e.source],b=positions[e.target];if(!a||!b)return null;const dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy)||1;return <line key={e.edge_id} x1={a[0]} y1={a[1]} x2={b[0]-dx/len*22} y2={b[1]-dy/len*22} stroke={color(e.relation)} strokeWidth="2" strokeDasharray={e.relation==='CONTRADICTS'?'5 3':undefined} markerEnd="url(#eg-arrow)"><title>{e.relation} · {e.reason}</title></line>})}
        {nodes.map(n=>{const p=positions[n.node_id];if(!p)return null;return <g key={n.node_id} transform={`translate(${p[0]} ${p[1]})`} className="eg-node" role="button" tabIndex={0} onKeyDown={e=>{if(e.key==='Enter')setSelected(n.node_id)}} onClick={()=>setSelected(n.node_id)}>
          {n.node_type.includes('VERSION')?<path d="M0 -19 L19 0 L0 19 L-19 0 Z" fill="#266e70" stroke="#73d4c5"/>:n.node_type==='EVIDENCE'?<circle r="17" fill="#805f32" stroke="#e3b871"/>:<rect x="-17" y="-14" width="34" height="28" rx="6" fill="#28465e" stroke="#83a9c5"/>}
          <text y="32" textAnchor="middle" fill="#d2e0ea" fontSize="11">{pretty(n.node_type).slice(0,22)}</text><title>{n.title}</title></g>})}</g></svg>
      <div className="eg-tags"><span>● SUPPORTS</span><span>● CONTRADICTS</span><span>◆ Version</span><span>■ Object</span></div>
      <h3>Selected relationships</h3>{visible.filter(e=>e.source===picked?.node_id||e.target===picked?.node_id).map(e=><details className="eg-edge" key={e.edge_id}><summary>{e.relation} · {e.reason}</summary><Json value={e}/><button onClick={()=>onFocus(e.source===picked?.node_id?e.target:e.source)}>Center connected object</button></details>)}</Box>
    <Box title="Object inspector"><Inspector node={picked} onFocus={onTrace}/>{picked&&<button onClick={()=>{onFocus(picked.node_id);setSelected(picked.node_id)}}>Center graph</button>}</Box></div></>
}
function Provenance({focus,onFocus,revision}:{focus:string;onFocus:(id:string)=>void;revision:number}) {
  const [direction,setDirection]=useState('backward')
  const trace=useLoad<Trace>(focus?'/evidence-graph/trace/'+focus+'?direction='+direction:null,revision)
  const n=trace.data?.nodes.find(x=>x.node_id===focus)
  return <><div className="filters"><label>Traversal<select value={direction} onChange={e=>setDirection(e.target.value)}><option value="backward">Back to sources</option><option value="forward">Forward to dependents</option></select></label></div>
    <div className="two-col"><Box title="Recorded lineage"><Notice error={trace.error}/>{trace.data?.nodes.map(x=><button className="list-item" key={x.node_id} onClick={()=>onFocus(x.node_id)}><strong>{x.title}</strong><small>{pretty(x.node_type)} · {(trace.data?.paths[x.node_id]||[]).length} steps</small></button>)}</Box>
    <Box title="Lineage inspector"><Inspector node={n} onFocus={onFocus}/><details><summary>Traversal paths</summary><Json value={trace.data?.paths}/></details></Box></div></>
}
function Registry({kind,revision,bump,onFocus}:{kind:'hypotheses'|'claims';revision:number;bump:()=>void;onFocus:(id:string)=>void}) {
  const data=useLoad<Knowledge[]>('/'+kind,revision), evidence=useLoad<Node[]>('/evidence',revision)
  const [selected,setSelected]=useState(''),[label,setLabel]=useState(''),[statement,setStatement]=useState(''),[claimType,setClaimType]=useState('DESCRIPTIVE'),[reason,setReason]=useState(''),[mode,setMode]=useState<'create'|'revise'>('create'),[ev,setEv]=useState(''),[relation,setRelation]=useState('SUPPORTS'),[status,setStatus]=useState('OPEN'),[error,setError]=useState('')
  const [regions,setRegions]=useState(''),[participants,setParticipants]=useState(''),[modality,setModality]=useState(''),[temporal,setTemporal]=useState(''),[assumptions,setAssumptions]=useState(''),[limitations,setLimitations]=useState(''),[falsification,setFalsification]=useState('')
  const [extra,setExtra]=useState<Record<string,string>>({})
  const [reviewReason,setReviewReason]=useState(''),[trigger,setTrigger]=useState('')
  const extraFields=['domain','hypothesis_type','cohort_id','population_scope','predicted_relationship','predicted_direction','predicted_outcome','analysis_run_id','method_reference','uncertainty_reference']
  const item=data.data?.find(x=>x.root.node_id===selected)||data.data?.[0], id=item?.root.node_id||''
  const history=useLoad<Node[]>(id?'/'+kind+'/'+id+'/history':null,revision)
  const links=useLoad<Edge[]>(id?'/'+kind+'/'+id+'/evidence':null,revision)
  async function action(fn:()=>Promise<unknown>){setError('');try{await fn();bump()}catch(e){setError(String(e))}}
  const split=(s:string)=>s.split(',').map(x=>x.trim()).filter(Boolean)
  function fill(m:'create'|'revise') {
    setMode(m)
    const v=m==='revise'?item?.current.metadata||{}:{}
    const list=(k:string)=>Array.isArray(v[k])?(v[k] as string[]).join(', '):''
    setLabel(String(v.label||''));setStatement(String(v.text||''));setClaimType(String(v.claim_type||'DESCRIPTIVE'))
    setRegions(list('regions'));setParticipants(list('participant_ids'));setModality(String(v.modality||''))
    setTemporal(String(v.temporal_scope||''));setAssumptions(list('assumptions'));setLimitations(list('limitations'));setFalsification(list('falsification_conditions'))
    setExtra(Object.fromEntries(extraFields.map(k=>[k,String(v[k]||'')])))
  }
  async function save(e:FormEvent){e.preventDefault();await action(async()=>{
    const content={label,text:statement,claim_type:claimType,regions:split(regions),participant_ids:split(participants),
      modality:modality||null,temporal_scope:temporal||null,assumptions:split(assumptions),limitations:split(limitations),
      falsification_conditions:split(falsification),...Object.fromEntries(extraFields.filter(k=>extra[k]).map(k=>[k,extra[k]]))}
    if(mode==='revise'&&item)await post('/'+kind+'/'+id+'/versions',{content,expected_version:item.current.node_id,reason,trigger_evidence:trigger?[trigger]:[]})
    else {const r=await post<{node_id:string}>('/'+kind,content);setSelected(r.node_id)}
    fill('create');setReason('');setTrigger('')
  })}
  return <><Notice error={error||data.error}/><div className="eg-layout"><Box title={kind==='claims'?'Claim registry':'Hypothesis registry'}>
    <button onClick={()=>fill('create')}>New {kind==='claims'?'claim':'hypothesis'}</button>
    {data.data?.map(x=><button key={x.root.node_id} className={'list-item '+(id===x.root.node_id?'chosen':'')} onClick={()=>setSelected(x.root.node_id)}><strong>{x.current.title}</strong><small>v{x.current.version} · {x.current.status}</small></button>)}</Box>
    <Box title="Register or revise"><form onSubmit={save} className="eg-form"><label>Action<select value={mode} onChange={e=>fill(e.target.value as 'create'|'revise')}><option value="create">Create</option><option value="revise" disabled={!item}>New version</option></select></label>
      <label>Label<input required value={label} onChange={e=>setLabel(e.target.value)}/></label><label>Scientific statement<textarea required value={statement} onChange={e=>setStatement(e.target.value)}/></label>
      {kind==='claims'&&<label>Claim type<select value={claimType} onChange={e=>setClaimType(e.target.value)}>{['DESCRIPTIVE','ASSOCIATIONAL','MODEL_DERIVED','PREDICTIVE','INTERVENTION_OBSERVATION','CAUSAL_INTERPRETATION'].map(t=><option key={t}>{t}</option>)}</select></label>}
      <details><summary>Scientific scope and assumptions</summary>
        <label>Region IDs, comma separated<input value={regions} onChange={e=>setRegions(e.target.value)}/></label>
        <label>Participant IDs, comma separated<input value={participants} onChange={e=>setParticipants(e.target.value)}/></label>
        <label>Modality<input value={modality} onChange={e=>setModality(e.target.value)}/></label>
        <label>Temporal scope<input value={temporal} onChange={e=>setTemporal(e.target.value)}/></label>
        <label>Assumptions<input value={assumptions} onChange={e=>setAssumptions(e.target.value)}/></label>
        <label>Limitations<input value={limitations} onChange={e=>setLimitations(e.target.value)}/></label>
        <label>Falsification conditions<input value={falsification} onChange={e=>setFalsification(e.target.value)}/></label>
        {extraFields.map(k=><label key={k}>{pretty(k)}<input value={extra[k]||''} onChange={e=>setExtra(v=>({...v,[k]:e.target.value}))}/></label>)}
      </details>
      {mode==='revise'&&<><label>Revision reason<input required value={reason} onChange={e=>setReason(e.target.value)}/></label>
        <NodePicker nodes={evidence.data||[]} value={trigger} onChange={setTrigger} label="Triggering evidence, optional"/></>}<button className="primary">Save {mode==='revise'?'version':'record'}</button></form>
      {item&&<><h3>Link evidence</h3><div className="eg-form"><NodePicker nodes={evidence.data||[]} value={ev} onChange={setEv} label="Evidence"/><label>Interpretation<select value={relation} onChange={e=>setRelation(e.target.value)}>{['SUPPORTS','CONTRADICTS','QUALIFIES'].map(r=><option key={r}>{r}</option>)}</select></label>
      <button disabled={!ev} onClick={()=>action(()=>post('/evidence-graph/link-evidence',{source:ev,target:id,relation,reason:'Manual scientific interpretation'}))}>Link evidence</button></div>
      <h3>Review status</h3><div className="eg-form"><label>New status<select value={status} onChange={e=>setStatus(e.target.value)}>{['OPEN','UNDER_REVIEW','SUPPORTED','CONTRADICTED','INCONCLUSIVE','REQUIRES_REASSESSMENT','ARCHIVED'].map(s=><option key={s}>{s}</option>)}</select></label>
      <label>Review reason<input value={reviewReason} onChange={e=>setReviewReason(e.target.value)}/></label>
      <button disabled={!reviewReason} onClick={()=>action(()=>post('/'+kind+'/'+id+'/status',{status,expected_version:item.current.node_id,reason:reviewReason}))}>Apply status</button></div></>}</Box>
    <Box title="Version history">{item?<><Inspector node={item.current} onFocus={onFocus}/>{history.data?.map(v=><details key={v.node_id}><summary>Version {v.version} · {v.status}</summary><Json value={v.metadata}/></details>)}<h3>Evidence relationships</h3><Json value={links.data||[]}/></>:<p>No records yet.</p>}</Box></div></>
}
function EvidenceView({revision,bump,onFocus}:{revision:number;bump:()=>void;onFocus:(id:string)=>void}) {
  const ev=useLoad<Node[]>('/evidence',revision), [type,setType]=useState('DERIVED'), [source,setSource]=useState(''),[description,setDescription]=useState(''),[error,setError]=useState(''),[selected,setSelected]=useState('')
  const [previous,setPrevious]=useState(''),[reason,setReason]=useState('')
  const [additional,setAdditional]=useState<string[]>([])
  const history=useLoad<Node[]>(selected?'/evidence/'+selected+'/history':null,revision)
  const types:Record<string,string>={DERIVED:'ANALYSIS_RESULT',DIRECT:'OBSERVATION_VERSION',QUALITY:'QUALITY_ASSESSMENT',EXPERIMENTAL:'EXPERIMENTAL_OUTCOME'}
  const sources=useLoad<Node[]>('/evidence-graph/nodes?type='+types[type]+'&limit=500',revision)
  async function save(e:FormEvent){e.preventDefault();try{setError('');const n=await post<Node>('/evidence',{source_node_id:source,additional_source_node_ids:additional,description,evidence_type:type,supersedes:previous||null,reason:reason||null});setSelected(n.node_id);setDescription('');setPrevious('');setReason('');setAdditional([]);bump()}catch(e){setError(String(e))}}
  return <><Notice error={error}/><div className="two-col"><Box title="Evidence explorer">{ev.data?.map(n=><button key={n.node_id} className={'list-item '+(selected===n.node_id?'chosen':'')} onClick={()=>setSelected(n.node_id)}><strong>{n.title}</strong><small>{n.status}</small></button>)}
    <Inspector node={ev.data?.find(n=>n.node_id===selected)} onFocus={onFocus}/>{history.data?.map(n=><details key={n.node_id}><summary>Evidence version {n.version} · {n.status}</summary><Json value={n.metadata}/></details>)}</Box><Box title="Register evidence"><form className="eg-form" onSubmit={save}><label>Evidence type<select value={type} onChange={e=>{setType(e.target.value);setSource('');setAdditional([])}}>{Object.keys(types).map(t=><option key={t}>{t}</option>)}</select></label>
    <NodePicker nodes={sources.data||[]} value={source} onChange={v=>{setSource(v);setAdditional([])}} label="Recorded source"/>
    <label>Additional sources, optional<select multiple value={additional} onChange={e=>setAdditional(Array.from(e.target.selectedOptions,o=>o.value))}>
      {sources.data?.filter(n=>n.node_id!==source).map(n=><option key={n.node_id} value={n.node_id}>{n.title}</option>)}</select></label>
    <label>Previous evidence, optional<select value={previous} onChange={e=>setPrevious(e.target.value)}><option value="">New evidence</option>{ev.data?.filter(n=>n.status!=='SUPERSEDED').map(n=><option key={n.node_id} value={n.node_id}>{n.title}</option>)}</select></label>
    {previous&&<label>Revision reason<input required value={reason} onChange={e=>setReason(e.target.value)}/></label>}
    <label>Description<textarea required value={description} onChange={e=>setDescription(e.target.value)}/></label><button className="primary" disabled={!source}>Register evidence</button></form></Box></div></>
}
function Contradictions({revision,onFocus}:{revision:number;onFocus:(id:string)=>void}) {
  const ev=useLoad<Node[]>('/evidence',revision), [a,setA]=useState(''),[b,setB]=useState('')
  const result=useLoad<unknown>(a?'/evidence/'+a+'/independence'+(b?'?other='+b:'' ):null,revision)
  const edges=useLoad<Edge[]>('/evidence-graph/edges?relation=CONTRADICTS&limit=1000',revision)
  return <div className="two-col"><Box title="Contradictory relationships">{edges.data?.map(e=><div className="eg-edge" key={e.edge_id}><button onClick={()=>onFocus(e.source)}>Evidence</button> contradicts <button onClick={()=>onFocus(e.target)}>Version</button><p>{e.reason}</p></div>)}{edges.data?.length===0&&<p>No recorded contradictions.</p>}</Box>
    <Box title="Evidence independence"><div className="eg-form"><NodePicker nodes={ev.data||[]} value={a} onChange={setA} label="First evidence"/><NodePicker nodes={ev.data||[]} value={b} onChange={setB} label="Compare with"/></div><p>Shared ancestry is recorded source overlap. Disjoint ancestry does not establish statistical independence.</p><Json value={result.data}/><Notice error={result.error}/></Box></div>
}
function ImpactView({revision,bump,onFocus}:{revision:number;bump:()=>void;onFocus:(id:string)=>void}) {
  const [type,setType]=useState('OBSERVATION_VERSION'),[id,setId]=useState(''),[reason,setReason]=useState(''),[correction,setCorrection]=useState(''),[plan,setPlan]=useState<Impact|null>(null),[result,setResult]=useState<unknown>(null),[error,setError]=useState(''),[review,setReview]=useState('')
  const nodes=useLoad<Node[]>('/evidence-graph/nodes?type='+type+'&limit=500',revision), queue=useLoad<Queue[]>('/evidence-graph/reassessment-queue',revision)
  async function run(execute=false){try{setError('');const body={node_id:id,reason,correction};if(execute&&plan){setResult(await post('/evidence-graph/invalidation/execute',{...body,preview_token:plan.preview_token}));setPlan(null);bump()}else{setPlan(await post<Impact>('/evidence-graph/invalidation/preview',body));setResult(null)}}catch(e){setError(String(e))}}
  return <><Notice error={error}/><div className="two-col"><Box title="Correction and impact"><div className="eg-form"><label>Source type<select value={type} onChange={e=>{setType(e.target.value);setId('');setPlan(null)}}>{['OBSERVATION_VERSION','ANALYSIS_RESULT','EVIDENCE','PROCESSING_OPERATION'].map(t=><option key={t}>{t}</option>)}</select></label>
    <NodePicker nodes={nodes.data||[]} value={id} onChange={v=>{setId(v);setPlan(null)}}/><label>Correction<textarea value={correction} onChange={e=>{setCorrection(e.target.value);setPlan(null)}}/></label>
    <label>Reason<input value={reason} onChange={e=>{setReason(e.target.value);setPlan(null)}}/></label><button disabled={!id||!reason||!correction} onClick={()=>run()}>Preview impact</button>
    {plan&&<><h3>{plan.affected.length} affected objects</h3>{plan.affected.map(a=><button key={a.node_id} className="list-item" onClick={()=>onFocus(a.node_id)}>{a.type} · {a.new}<small>{a.node_id} · {a.path.length} steps</small></button>)}<button className="primary" onClick={()=>run(true)}>Execute correction</button></>}</div>{result!=null&&<Json value={result}/>}</Box>
    <Box title="Reassessment queue"><label>Review reason<input value={review} onChange={e=>setReview(e.target.value)}/></label>{queue.data?.map(q=><div className="eg-edge" key={q.queue_id}><button onClick={()=>onFocus(q.node_id)}>Inspect version</button> {q.status}<p>{q.reason}</p>{q.status==='PENDING'&&<button disabled={!review} onClick={async()=>{try{await post('/evidence-graph/reassessment-queue/'+q.queue_id+'/review',{reason:review});setReview('');bump()}catch(e){setError(String(e))}}}>Mark reviewed</button>}</div>)}</Box></div></>
}
function Audit({revision,onFocus}:{revision:number;onFocus:(id:string)=>void}) {
  const [op,setOp]=useState(''),[actor,setActor]=useState(''),[target,setTarget]=useState('')
  const data=useLoad<Record<string,unknown>[]>('/evidence-graph/audit?limit=200'+(op?'&operation='+enc(op):'')+(actor?'&actor='+enc(actor):'')+(target?'&target='+enc(target):''),revision)
  return <Box title="Scientific audit history"><div className="filters"><label>Operation<input value={op} onChange={e=>setOp(e.target.value)} placeholder="STATUS_TRANSITION"/></label>
    <label>Actor<select value={actor} onChange={e=>setActor(e.target.value)}><option value="">All</option><option>HUMAN</option><option>SYSTEM</option><option>FUTURE_AGENT</option></select></label><label>Target ID<input value={target} onChange={e=>setTarget(e.target.value)}/></label></div>
    <Notice error={data.error}/><div className="eg-scroll">{data.data?.map(a=><details key={String(a.audit_id)}><summary>{String(a.operation)} · {String(a.timestamp)} · {String(a.actor_type)}</summary><Json value={a}/>{String(a.target).startsWith('eg-')&&<button onClick={()=>onFocus(String(a.target))}>Inspect target</button>}</details>)}</div></Box>
}
export function ScientificEvidenceLab({focusId='',onReasoning}:{focusId?:string;onReasoning?:(id:string)=>void}) {
  const [tab,setTab]=useState(focusId?'Provenance':'Graph'),[focus,setFocus]=useState(focusId),[revision,setRevision]=useState(0),[error,setError]=useState('')
  const summary=useLoad<Summary>('/evidence-graph/summary',revision)
  const initial=useLoad<Node[]>(summary.data?'/evidence-graph/nodes?type=ANALYSIS_RESULT&limit=1':null,revision)
  const fallback=useLoad<Node[]>(summary.data?'/evidence-graph/nodes?type=OBSERVATION_VERSION&limit=1':null,revision)
  useEffect(()=>{const n=initial.data?.[0]||fallback.data?.[0];if(!focus&&n)setFocus(n.node_id)},[focus,initial.data,fallback.data])
  function onFocus(id:string){setFocus(id);setTab('Provenance')}
  const bump=()=>setRevision(x=>x+1)
  return <><div className="eg-tags"><span className="badge teal">Persistent scientific graph</span><span>{Object.values(summary.data?.nodes||{}).reduce((a,b)=>a+b,0)} objects</span><span>{Object.values(summary.data?.edges||{}).reduce((a,b)=>a+b,0)} relationships</span></div>
    {onReasoning&&<div className="eg-controls"><button onClick={()=>onReasoning(focus)}>Explore scientific reasoning →</button></div>}
    <div className="tabs eg-tabs">{['Graph','Provenance','Evidence','Hypotheses','Claims','Contradictions','Impact','Audit'].map(t=><button key={t} className={tab===t?'chosen':''} onClick={()=>setTab(t)}>{t}</button>)}</div>
    <Notice error={error||summary.error}/>
    {tab==='Graph'&&<GraphView summary={summary.data} revision={revision} focus={focus} onFocus={id=>setFocus(id)} onTrace={onFocus}/>}
    {tab==='Provenance'&&<Provenance focus={focus} onFocus={onFocus} revision={revision}/>}
    {tab==='Evidence'&&<EvidenceView revision={revision} bump={bump} onFocus={onFocus}/>}
    {(tab==='Hypotheses'||tab==='Claims')&&<Registry key={tab} kind={tab==='Claims'?'claims':'hypotheses'} revision={revision} bump={bump} onFocus={onFocus}/>}
    {tab==='Contradictions'&&<Contradictions revision={revision} onFocus={onFocus}/>}
    {tab==='Impact'&&<ImpactView revision={revision} bump={bump} onFocus={onFocus}/>}
    {tab==='Audit'&&<Audit revision={revision} onFocus={onFocus}/>}
    <div className="eg-controls"><button onClick={async()=>{try{await post('/evidence-graph/sync',{});bump()}catch(e){setError(String(e))}}}>Refresh source references</button><button onClick={async()=>{try{await post('/evidence-graph/demo',{});bump();setTab('Hypotheses')}catch(e){setError(String(e))}}}>Run synthetic evidence demonstration</button></div></>
}


