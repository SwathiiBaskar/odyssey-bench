import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import { api } from './types'

type Row = Record<string, unknown>
type Observation = {observation_id:string; dataset_id:string; cohort_id:string; participant_id:string;
  session_id:string; modality:string; origin:string; task:string|null; node_ids:string[]}
type Catalog = {datasets:{dataset_id:string;name:string}[]; cohorts:{cohort_id:string;dataset_id:string}[];
  participants:{participant_id:string;dataset_id:string;cohort_id:string}[];
  sessions:{session_id:string;participant_id:string;dataset_id?:string}[]; observations:Observation[]}
type Objective = {title:string; scientific_question:string; description:string; target_dataset_ids:string[];
  target_cohort_ids:string[]; target_participant_ids:string[]; target_session_ids:string[];
  target_observation_ids:string[]; allowed_modalities:string[]; analysis_preferences:string[];
  desired_outputs:string[]; investigation_constraints:string[]; tool_budget:number; analysis_budget:number;
  maximum_steps:number; maximum_runtime:number; investigation_seed:number}
type Run = {investigation_id:string; objective:Objective; status:string; updated_at:string;
  budgets:{tool_calls:number; analyses:number; steps:number; elapsed_seconds:number}; warnings:string[];
  current_task:string|null; report_id:string|null; stop_reason:string|null}
type Task = {task_id:string; task_type:string; title:string; status:string; dependencies:string[];
  execution_order:number; decision_rationale:string; required_tools:string[]; tool_input:Row; result_references:string[]}
type Plan = {tasks:Task[]; versions:{version:number;reason:string;tasks:Task[]}[]}
type Status = {status:string;current_task:string|null; completed_tasks:number;total_tasks:number; warnings:string[]}
type Entry = Row & {record_id:string;timestamp:string}
type Finding = {statement:string; observation_id:string;analysis_run_id:string; evidence_id:string|null;
  provenance_node_id:string|null; origin:string; modality:string;task:string|null;participant_id:string;
  session_id:string;quality_warnings:string[];uncertainty:Row}
type Report = {report_id:string;investigation_id:string;objective:Objective;status:string;findings:Finding[];
  data_sources:Row[];quality_findings:Row[];analyses:Row[];limitations:string[];unresolved_questions:string[];
  evidence_references:string[];provenance_references:string[];checksum:string;reproducibility:Row;
  reasoning?:{set_id?:string;outcome?:string}}
type Comparison = {participant_id:string;method:string;nodes:string[];
  sessions:{session_id:string;analysis_run_id:string;value:number}[];interpretation:string}
type Scenario = {title:string;available:boolean;objective?:Objective;reason?:string}
type Navigate = (section:string, focus:string)=>void
const terminal = ['COMPLETED','COMPLETED_WITH_WARNINGS','BLOCKED','FAILED','CANCELLED']
const post = <T,>(path:string, body?:unknown) => api<T>(path,{method:'POST',
  headers:{'Content-Type':'application/json'},...(body===undefined?{}:{body:JSON.stringify(body)})})
const pretty=(s:string)=>s.replaceAll('_',' ')
const text=(v:unknown)=>typeof v==='string'?v:JSON.stringify(v)
function Box({title,eyebrow,children}:{title:string;eyebrow?:string;children:ReactNode}) {
  return <section className="panel"><div className="panel-head"><div>{eyebrow&&<div className="eyebrow">{eyebrow}</div>}
    <h2>{title}</h2></div></div>{children}</section>
}

function PlanGraph({tasks,onSelect,selected}:{tasks:Task[];onSelect:(id:string)=>void;selected:string}) {
  const graph=useMemo(()=>{
    const byId=new Map(tasks.map(t=>[t.task_id,t])),depth=new Map<string,number>()
    function level(id:string):number {
      if(depth.has(id))return depth.get(id)||0
      const t=byId.get(id)
      const d=t?.dependencies.length?1+Math.max(...t.dependencies.map(level)):0
      depth.set(id,d);return d
    }
    const slots=new Map<number,number>(),positions=new Map<string,{x:number;y:number}>()
    tasks.forEach(t=>{const d=level(t.task_id),slot=slots.get(d)||0;slots.set(d,slot+1)
      positions.set(t.task_id,{x:16+d*225,y:16+slot*76})})
    return {positions,width:Math.max(240,...Array.from(positions.values(),p=>p.x+215)),
      height:Math.max(92,...Array.from(positions.values(),p=>p.y+66))}
  },[tasks])
  return <div className="inv-graph-scroll"><div className="inv-graph" style={{width:graph.width,height:graph.height}}>
    <svg width={graph.width} height={graph.height} aria-hidden="true"><defs><marker id="inv-arrow" markerWidth="7"
      markerHeight="7" refX="6" refY="3" orient="auto"><path d="M0 0 L6 3 L0 6 Z" fill="#778e88"/></marker></defs>
      {tasks.flatMap(t=>t.dependencies.map(d=>{const a=graph.positions.get(d),b=graph.positions.get(t.task_id)
        if(!a||!b)return null
        return <path key={d+t.task_id} d={'M '+(a.x+196)+' '+(a.y+28)+' C '+(a.x+210)+' '+(a.y+28)+
          ', '+(b.x-14)+' '+(b.y+28)+', '+b.x+' '+(b.y+28)} fill="none" stroke="#778e88"
          markerEnd="url(#inv-arrow)"/>}))}</svg>
    {tasks.map(t=>{const p=graph.positions.get(t.task_id);return p&&<button key={t.task_id}
      className={'inv-node '+(selected===t.task_id?'chosen ':'')+t.status.toLowerCase()}
      style={{left:p.x,top:p.y}} onClick={()=>onSelect(t.task_id)}>
      <strong>{t.title}</strong><small>{t.execution_order} · {pretty(t.status)}</small></button>})}
  </div></div>
}
function PlanView({plan}:{plan:Plan|null}) {
  const [selected,setSelected]=useState(''),[version,setVersion]=useState(0)
  if(!plan)return <Empty>No plan has been generated.</Empty>
  const snap=plan.versions.find(v=>v.version===version)
  const tasks=snap?.tasks||plan.tasks
  const task=tasks.find(t=>t.task_id===selected)
  const prev=plan.versions.find(v=>v.version===version-1)
  const added=prev&&snap?tasks.filter(t=>!prev.tasks.some(p=>p.task_id===t.task_id)):[]
  return <><Box title="Dependency plan" eyebrow="TASK GRAPH">
    <label>Plan version<select value={version} onChange={e=>{setVersion(+e.target.value);setSelected('')}}>
      <option value={0}>Current execution state</option>{plan.versions.map(v=><option key={v.version} value={v.version}>
        Version {v.version} · {v.reason}</option>)}</select></label>
    {snap&&<p className="chart-note">{snap.reason}{prev?' · '+added.length+' tasks added':''}</p>}
    <PlanGraph tasks={tasks} selected={selected} onSelect={setSelected}/></Box>
    <Box title="Task inspector">{task?<><Badge value={task.status}/><h3>{task.title}</h3>
      <p>{task.decision_rationale}</p><Json value={{dependencies:task.dependencies,tools:task.required_tools,
        input:task.tool_input,outputs:task.result_references}}/></>:<Empty>Select a task in the graph to inspect its dependencies and outputs.</Empty>}</Box></>
}
function EntryView({items,title}:{items:Entry[];title:string}) {
  const [selected,setSelected]=useState('')
  const entry=items.find(x=>x.record_id===selected)
  return <Box title={title}><div className="inv-explorer"><div className={'inv-list '+(title==='Research timeline'?'inv-timeline':'')}>{items.map(x=><button key={x.record_id}
    className={'list-item '+(selected===x.record_id?'chosen':'')} onClick={()=>setSelected(x.record_id)}>
    {title==='Research timeline'&&<small>{new Date(x.timestamp).toLocaleTimeString()}</small>}
    <strong>{text(x.tool_id||x.kind||x.source||x.selected_action||x.scope_type||x.record_id)}</strong>
    <small>{text(x.status||x.actual_result||'')} · {new Date(x.timestamp).toLocaleTimeString()}</small></button>)}
    {!items.length&&<Empty>No records yet.</Empty>}</div>
    <div>{entry?<Json value={entry}/>:<Empty>Select a record to inspect its details.</Empty>}</div></div></Box>
}
function ReportView({report,onNavigate}:{report:Report;onNavigate:Navigate}) {
  const base='/api/investigations/'+report.investigation_id+'/report/export'
  const comparisons=(report.reproducibility.comparisons||[]) as Comparison[]
  return <><Box title={report.objective.title} eyebrow="RESEARCH REPORT">
    <Badge value={report.status}/><p>{report.objective.scientific_question}</p>
    <div className="inv-controls"><a className="inv-link" href={base+'?format=markdown'}>Export Markdown</a>
      <a className="inv-link" href={base+'?format=json'}>Export JSON</a>
      {report.reasoning?.set_id&&<button onClick={()=>onNavigate('Scientific Reasoning',report.reasoning?.set_id||'')}>Explore reasoning</button>}</div>
    <h3>Scientific findings</h3>{report.findings.map(f=><article className="inv-finding" key={f.analysis_run_id}>
      <div className="inv-tags"><Badge value={f.origin}/><Badge value={f.modality}/></div>
      <p>{f.statement}</p><small>{f.participant_id} · {f.session_id} {f.task?' · Task '+f.task:''}</small>
      <div className="inv-controls"><button onClick={()=>onNavigate(f.origin==='SYNTHETIC'?'Environment':'Observations',
        f.origin==='SYNTHETIC'?f.session_id:f.observation_id)}>View observation</button>
        <button onClick={()=>onNavigate('Scientific Analysis',f.analysis_run_id)}>View analysis</button>
        {f.evidence_id&&<button onClick={()=>onNavigate('Scientific Evidence',f.evidence_id||'')}>Trace evidence</button>}
        <button onClick={()=>onNavigate('Participants',f.participant_id)}>View participant</button></div>
      {f.quality_warnings.map(w=><p className="chart-note" key={w}>{w}</p>)}
      <details><summary>Uncertainty</summary><Json value={f.uncertainty}/></details>
    </article>)}
    {!report.findings.length&&<Empty>No usable scientific findings were established.</Empty>}</Box>
    {comparisons.length>0&&<Box title="Longitudinal comparisons">{comparisons.map(c=><article className="inv-finding"
      key={c.participant_id+c.nodes.join('-')}><h3>{c.nodes.join(' · ')}</h3><p>{c.participant_id} · {c.method}</p>
      <div className="table-wrap"><table><thead><tr><th>Session</th><th>Estimate</th><th>Analysis</th></tr></thead>
        <tbody>{c.sessions.map(s=><tr key={s.session_id}><td>{s.session_id}</td><td>{s.value.toFixed(4)}</td>
          <td><button onClick={()=>onNavigate('Scientific Analysis',s.analysis_run_id)}>View analysis</button></td></tr>)}</tbody>
      </table></div><p className="chart-note">{c.interpretation}</p></article>)}</Box>}
    <Box title="Population and data sources"><Json value={report.data_sources}/></Box>
    <Box title="Quality findings"><Json value={report.quality_findings}/></Box>
    <Box title="Analysis methods"><Json value={report.analyses}/></Box>
    <Box title="Limitations and unresolved questions"><ul>{[...report.limitations,...report.unresolved_questions].map((x,i)=><li key={i}>{x}</li>)}</ul></Box>
    <Box title="Reproducibility"><p className="chart-note">Checksum · {report.checksum}</p><Json value={report.reproducibility}/></Box></>
}
export function InvestigatorLab({onNavigate,reportMode=false}:{onNavigate:Navigate;reportMode?:boolean}) {
  const [runs,setRuns]=useState<Run[]>([]),[catalog,setCatalog]=useState<Catalog|null>(null)
  const [agents,setAgents]=useState<Row[]>([]),[scenarios,setScenarios]=useState<Record<string,Scenario>>({})
  const [selected,setSelected]=useState(''),[tab,setTab]=useState(reportMode?'Report':'Overview')
  const [status,setStatus]=useState<Status|null>(null),[plan,setPlan]=useState<Plan|null>(null)
  const [entries,setEntries]=useState<Entry[]>([]),[report,setReport]=useState<Report|null>(null)
  const [error,setError]=useState(''),[revision,setRevision]=useState(0),[search,setSearch]=useState('')
  const run=runs.find(r=>r.investigation_id===selected)
  useEffect(()=>{
    let live=true
    Promise.all([api<Run[]>('/investigations'),api<Catalog>('/investigator/catalog'),
      api<Row[]>('/agents'),api<Record<string,Scenario>>('/investigator/scenarios')])
      .then(([r,c,a,s])=>{if(live){setRuns(r);setCatalog(c);setAgents(a);setScenarios(s)}})
      .catch(e=>{if(live)setError(String(e))})
    return ()=>{live=false}
  },[revision])
  const active=!!run&&!terminal.includes(run.status)&&run.status!=='PAUSED'&&run.status!=='CREATED'
  useEffect(()=>{setStatus(null);setPlan(null);setEntries([]);setReport(null)},[selected,tab])
  useEffect(()=>{
    if(!active)return
    const timer=setInterval(()=>setRevision(v=>v+1),2500)
    return ()=>clearInterval(timer)
  },[active])
  useEffect(()=>{
    let live=true
    if(!selected)return
    const base='/investigations/'+selected
    const endpoint:Record<string,string>={'Timeline':'timeline','Tools':'tool-calls','Decisions':'decisions',
      'Memory':'memory','Checkpoints':'checkpoints'}
    const requests:Promise<unknown>[]=[api<Status>(base+'/status').then(x=>{if(live)setStatus(x)})]
    if(tab==='Plan')requests.push(api<Plan>(base+'/plan').then(x=>{if(live)setPlan(x)}))
    if(endpoint[tab])requests.push(api<Entry[]>(base+'/'+endpoint[tab]).then(x=>{if(live)setEntries(x)}))
    if(tab==='Report'&&run?.report_id)requests.push(api<Report>(base+'/report').then(x=>{if(live)setReport(x)}))
    Promise.all(requests).catch(e=>{if(live)setError(String(e))})
    return ()=>{live=false}
  },[selected,tab,revision,run?.report_id])
  async function start(obj:Objective) {
    const created=await post<Run>('/investigations',obj)
    await post('/investigations/'+created.investigation_id+'/start')
    setSelected(created.investigation_id);setTab('Timeline');setRevision(v=>v+1);setError('')
  }
  async function control(command:string) {
    setError('')
    try {await post('/investigations/'+selected+'/'+command);setRevision(v=>v+1)}
    catch(e){setError(String(e))}
  }
  async function scenario(id:string) {
    setError('')
    try {const r=await post<Run>('/investigator/scenarios/'+id+'/start')
      setSelected(r.investigation_id);setTab('Timeline');setRevision(v=>v+1)}catch(e){setError(String(e))}
  }
  const tabs=['Overview','New investigation','Plan','Timeline','Tools','Decisions','Memory','Checkpoints','Report']
  function selectTab(t:string){setTab(t);setError('')}
  const filtered=runs.filter(r=>(r.objective.title+' '+r.investigation_id+' '+r.status).toLowerCase().includes(search.toLowerCase()))
  return <><div className="tabs inv-tabs">{tabs.map(t=><button key={t} className={tab===t?'chosen':''}
    onClick={()=>selectTab(t)}>{t}</button>)}</div><ErrorNote error={error}/>
    {tab==='Overview'&&<>
      <div className="metrics">{[['Active',runs.filter(r=>!terminal.includes(r.status)&&r.status!=='PAUSED'&&r.status!=='CREATED').length],
        ['Completed',runs.filter(r=>r.status==='COMPLETED').length],
        ['Partial',runs.filter(r=>r.status==='COMPLETED_WITH_WARNINGS'||r.status==='BLOCKED').length],
        ['Failed',runs.filter(r=>r.status==='FAILED').length]].map(([label,n])=><div key={label}>
          <small>{label}</small><strong>{n}</strong><span>Investigations</span></div>)}</div>
      <Box title="Agent registry" eyebrow="INVESTIGATOR"><div className="detail-list">{agents.map(a=><div key={text(a.agent_id)}>
        <strong>{text(a.name)}</strong><span>{text(a.provider)} · {text(a.status)}</span></div>)}</div></Box>
      <Box title="Reference investigations"><div className="inv-scenarios">{Object.entries(scenarios).map(([id,s])=>
        <article key={id}><small>SCENARIO {id}</small><h3>{s.title}</h3>
        <p>{s.reason||(s.available?'Uses currently available observation records.':'Data unavailable.')}</p>
        <button disabled={!s.available} onClick={()=>void scenario(id)}>Run investigation</button></article>)}</div></Box>
      <Box title="Recent research reports"><div className="inv-history">
        {runs.filter(r=>r.report_id).slice(0,5).map(r=><button key={r.investigation_id} className="list-item"
          onClick={()=>{setSelected(r.investigation_id);setTab('Report')}}><strong>{r.objective.title}</strong>
          <small>{pretty(r.status)}</small></button>)}
        {!runs.some(r=>r.report_id)&&<Empty>No reports have been generated.</Empty>}
      </div></Box></>}
    {tab==='New investigation'&&<>{catalog?<ObjectiveForm catalog={catalog} onStart={start}/>:<Empty>Loading available resources…</Empty>}</>}
    {tab!=='New investigation'&&<Box title={reportMode?'Research reports':'Investigation history'} eyebrow="PERSISTED RUNS">
      <label>Filter history<input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Title, ID or status"/></label>
      <div className="inv-history">{filtered.filter(r=>!reportMode||!!r.report_id).map(r=><button key={r.investigation_id}
        className={'list-item '+(selected===r.investigation_id?'chosen':'')} onClick={()=>{setSelected(r.investigation_id)
          setTab(reportMode?'Report':'Timeline')}}><strong>{r.objective.title}</strong><small>{pretty(r.status)} · {r.investigation_id}</small>
      </button>)}</div>{!filtered.length&&<Empty>No investigations yet. Create an objective or run a reference scenario.</Empty>}</Box>}
    {run&&tab!=='Overview'&&tab!=='New investigation'&&<Box title={run.objective.title} eyebrow="INVESTIGATION STATUS">
      <div className="inv-tags"><Badge value={status?.status||run.status}/><code>{run.investigation_id}</code></div>
      <p>{run.objective.scientific_question}</p>
      <div className="inv-controls">
        {run.status==='CREATED'&&<button onClick={()=>void control('start')}>Start</button>}
        {active&&<button onClick={()=>void control('pause')}>Pause</button>}
        {run.status==='PAUSED'&&<button onClick={()=>void control('resume')}>Resume</button>}
        {!terminal.includes(run.status)&&<button onClick={()=>void control('cancel')}>Cancel</button>}
      </div>
      <div className="inv-budget"><span>Tasks {status?.completed_tasks||0} / {status?.total_tasks||0}</span>
        <span>Tools {run.budgets.tool_calls} / {run.objective.tool_budget}</span>
        <span>Analyses {run.budgets.analyses} / {run.objective.analysis_budget}</span>
        <span>Steps {run.budgets.steps} / {run.objective.maximum_steps}</span></div>
      {run.stop_reason&&<p className="chart-note">{run.stop_reason}</p>}
      {run.warnings.map(w=><p key={w} className="chart-note">{w}</p>)}</Box>}
    {!run&&!['Overview','New investigation'].includes(tab)&&<Empty>Select an investigation from history.</Empty>}
    {run&&tab==='Plan'&&<PlanView plan={plan}/>}
    {run&&['Timeline','Tools','Decisions','Memory','Checkpoints'].includes(tab)&&<EntryView key={tab}
      items={entries} title={tab==='Timeline'?'Research timeline':tab+' explorer'}/>}
    {run&&tab==='Memory'&&<Box title="Cross-investigation memory"><p>Search by participant to keep scientific scopes separate.</p>
      <button disabled={!run.objective.target_participant_ids.length} onClick={()=>{const id=run.objective.target_participant_ids[0]
        api<Entry[]>('/memory/search?participant_id='+encodeURIComponent(id)).then(setEntries).catch(e=>setError(String(e)))}}>
        Retrieve selected participant history</button></Box>}
    {run&&tab==='Report'&&(report?<ReportView report={report} onNavigate={onNavigate}/>:<Empty>Report is not available until the investigation finishes.</Empty>)}
  </>
}

function Json({value}:{value:unknown}) {return <pre className="metadata-view">{JSON.stringify(value,null,2)}</pre>}
function Empty({children}:{children:ReactNode}) {return <div className="state">{children}</div>}
function ErrorNote({error}:{error:string}) {return error?<div className="state error" role="alert">{error}</div>:null}
function Badge({value}:{value:string}) {return <span className={'badge '+(value.includes('COMPLETED')?'teal':'')}>{pretty(value)}</span>}
function multi(items:string[], value:string[], change:(v:string[])=>void) {
  return items.map(item=><label className="inline-check" key={item}><input type="checkbox"
    checked={value.includes(item)} onChange={e=>change(e.target.checked?[...value,item]:value.filter(x=>x!==item))}/>{pretty(item)}</label>)
}
function Picker({label,items,value,change,all}:{label:string;items:{id:string;name:string}[];value:string[];
  change:(v:string[])=>void;all:string}) {
  return <label>{label}<select multiple size={Math.min(5,Math.max(2,items.length))} value={value}
    onChange={e=>change(Array.from(e.target.selectedOptions,o=>o.value))}>
    <option value="" disabled>{all}</option>{items.map(i=><option key={i.id} value={i.id}>{i.name}</option>)}</select>
    <small>Leave unselected to include all.</small></label>
}
function ObjectiveForm({catalog,onStart}:{catalog:Catalog;onStart:(o:Objective)=>Promise<void>}) {
  const [obj,setObj]=useState<Objective>({title:'',scientific_question:'',description:'',target_dataset_ids:[],
    target_cohort_ids:[],target_participant_ids:[],target_session_ids:[],target_observation_ids:[],
    allowed_modalities:['fMRI','EEG'],analysis_preferences:['functional'],desired_outputs:['functional'],
    investigation_constraints:[],tool_budget:100,analysis_budget:4,maximum_steps:100,maximum_runtime:600,investigation_seed:42})
  const [issues,setIssues]=useState<string[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  const update=<K extends keyof Objective,>(key:K,value:Objective[K])=>setObj(o=>({...o,[key]:value}))
  const people=catalog.participants.filter(p=>(!obj.target_dataset_ids.length||obj.target_dataset_ids.includes(p.dataset_id))&&
    (!obj.target_cohort_ids.length||obj.target_cohort_ids.includes(p.cohort_id)))
  const sessions=catalog.sessions.filter(s=>people.some(p=>p.participant_id===s.participant_id)&&
    (!obj.target_participant_ids.length||obj.target_participant_ids.includes(s.participant_id)))
  async function submit(e:FormEvent, start:boolean) {
    e.preventDefault();setBusy(true);setError('');setIssues([])
    try {
      const validation=await post<{valid:boolean;issues:{message:string;severity:string}[]}>('/research-objectives/validate',obj)
      setIssues(validation.issues.map(i=>i.severity+': '+i.message))
      if(start&&validation.valid)await onStart(obj)
    } catch(e){setError(String(e))} finally{setBusy(false)}
  }
  return <Box title="Configure research objective" eyebrow="NEW INVESTIGATION"><form onSubmit={e=>void submit(e,true)}>
    <div className="inv-form"><label>Objective title<input required minLength={3} value={obj.title}
      onChange={e=>update('title',e.target.value)}/></label>
      <label>Scientific question<textarea required minLength={5} value={obj.scientific_question}
        onChange={e=>update('scientific_question',e.target.value)}/></label>
      <Picker label="Datasets" items={catalog.datasets.map(d=>({id:d.dataset_id,name:d.name+' · '+d.dataset_id}))}
        value={obj.target_dataset_ids} change={v=>setObj(o=>({...o,target_dataset_ids:v,target_cohort_ids:[],target_participant_ids:[],target_session_ids:[]}))} all="Datasets"/>
      <Picker label="Cohorts" items={catalog.cohorts.filter(c=>!obj.target_dataset_ids.length||obj.target_dataset_ids.includes(c.dataset_id))
        .map(c=>({id:c.cohort_id,name:c.cohort_id}))} value={obj.target_cohort_ids}
        change={v=>setObj(o=>({...o,target_cohort_ids:v,target_participant_ids:[],target_session_ids:[]}))} all="Cohorts"/>
      <Picker label="Participants" items={people.map(p=>({id:p.participant_id,name:p.participant_id}))}
        value={obj.target_participant_ids} change={v=>setObj(o=>({...o,target_participant_ids:v,target_session_ids:[]}))} all="Participants"/>
      <Picker label="Sessions" items={sessions.map(s=>({id:s.session_id,name:s.session_id}))}
        value={obj.target_session_ids} change={v=>update('target_session_ids',v)} all="Sessions"/>
    </div><div className="inv-options"><fieldset><legend>Permitted modalities</legend>
      {multi(['fMRI','EEG'],obj.allowed_modalities,v=>update('allowed_modalities',v))}</fieldset>
      <fieldset><legend>Analysis and desired outputs</legend>
      {multi(['signal','functional','effective','latent','longitudinal'],obj.analysis_preferences,
        v=>setObj(o=>({...o,analysis_preferences:v,desired_outputs:v})) )}</fieldset>
      <fieldset><legend>Source constraint</legend><select value={obj.investigation_constraints[0]||''}
        onChange={e=>update('investigation_constraints',e.target.value?[e.target.value]:[])}>
        <option value="">Any recorded source</option><option value="real_only">Real only</option>
        <option value="synthetic_only">Synthetic only</option></select></fieldset></div>
    <div className="inv-form">{([['tool_budget','Tool calls',1,1000],['analysis_budget','Analyses',0,100],
      ['maximum_steps','Maximum steps',1,1000],['maximum_runtime','Runtime seconds',5,7200],
      ['investigation_seed','Reproducibility seed',0,4294967295]] as const).map(([key,label,min,max])=>
      <label key={key}>{label}<input type="number" required min={min} max={max} value={obj[key]}
        onChange={e=>update(key,Number(e.target.value))}/></label>)}</div>
    <p className="chart-note">Full recordings are analysed. Independent datasets retain their own participant identities.</p>
    <div className="inv-controls"><button type="button" disabled={busy} onClick={e=>void submit(e as unknown as FormEvent,false)}>Validate scope</button>
      <button className="primary" disabled={busy}>Create and start investigation</button></div>
    <ErrorNote error={error}/>{issues.map((i,n)=><p className="chart-note" key={n}>{i}</p>)}
  </form></Box>
}

