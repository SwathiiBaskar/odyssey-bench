import { useEffect, useState, type ReactNode, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { api, defaultConfig, type Config, type Dataset, type Participant, type Region, type World, type Matrix } from './types'
import { Connectivity, Adjacency, Heatmap } from './charts'
import { ObservationLab } from './ObservationLab'
import { EnvironmentLab } from './EnvironmentLab'
import { ScientificEvidenceLab } from './ScientificEvidenceLab'
import { ScientificAnalysisLab } from './ScientificAnalysisLab'
import { InvestigatorLab } from './InvestigatorLab'
import { ScientificReasoningLab } from './ScientificReasoningLab'
import { ActiveInvestigationLab } from './ActiveInvestigationLab'
import { EvaluationLab } from './EvaluationLab'
import { BenchmarkLab } from './BenchmarkLab'
import './style.css'

const sections = ['Overview','Data Sources','Participants','Brain Atlas','Neural World','Observations','Environment','Interventions','Scientific Analysis','Investigator','Scientific Evidence','Scientific Reasoning','Active Investigation','Evaluation','Benchmark','Reports']
const symbols = ['◈','▤','♙','◇','⌘','≋','▧','◎','∿','◉','⌗','≔','⤴','▥','▦','▤']
function useResource<T>(path: string | null, revision=0) {
  const [data,setData]=useState<T | null>(null)
  const [error,setError]=useState('')
  useEffect(()=>{
    let live=true
    setData(null); setError('')
    if(path) api<T>(path).then(v=>{if(live)setData(v)}).catch(e=>{if(live)setError(String(e))})
    return ()=>{live=false}
  },[path,revision])
  return {data,error}
}
function State({error, children}: {error?:string; children?:ReactNode}) {
  return <div className={'state '+(error?'error':'')}>{error||children||'Loading data…'}</div>
}
function Panel({title, eyebrow, children, action}: {title:string; eyebrow?:string; children:ReactNode; action?:ReactNode}) {
  return <section className="panel"><div className="panel-head"><div>{eyebrow&&<div className="eyebrow">{eyebrow}</div>}<h2>{title}</h2></div>{action}</div>{children}</section>
}
function Badge({children, tone='neutral'}: {children:ReactNode; tone?:string}) {
  return <span className={'badge '+tone}>{children}</span>
}
function ConfigForm({onGenerate}: {onGenerate:(c:Config)=>Promise<void>}) {
  const [config,setConfig]=useState(defaultConfig)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  async function submit(e:FormEvent) {
    e.preventDefault();setBusy(true);setError('')
    try {await onGenerate(config)} catch(err){setError(String(err))} finally {setBusy(false)}
  }
  const fields: [keyof Config,string,number,number,number][] = [
    ['seed','Root seed',0,4294967295,1],['participants','Participants',1,20,1],
    ['sessions','Sessions / participant',1,8,1],['regions','Regions',4,20,1],
    ['time_steps','Time steps',16,2000,1],['structural_density','Edge probability',0.05,0.8,0.01],
    ['process_noise','Process noise SD',0.01,1,0.01]]
  return <form onSubmit={submit}><div className="form-grid">{fields.map(([key,label,min,max,step])=><label key={key}>{label}
    <input type="number" required min={min} max={max} step={step} value={config[key]}
      onChange={e=>setConfig({...config,[key]:Number(e.target.value)})}/></label>)}</div>
    {error&&<State error={error}/>}<button className="primary" disabled={busy}>{busy?'Generating…':'Generate world'} <span>→</span></button></form>
}
function App() {
  const [focus,setFocus]=useState('')
  function navigate(sectionName:string,id='') {
    setFocus(id);setSection(sectionName);window.scrollTo(0,0)
  }
  const [section,setSection]=useState('Overview')
  const [revision,setRevision]=useState(0)
  const [selected,setSelected]=useState('')
  const datasets=useResource<Dataset[]>('/datasets',revision)
  const people=useResource<Participant[]>('/participants',revision)
  const worlds=useResource<World[]>('/worlds',revision)
  const world=worlds.data?.find(w=>w.world_id===selected)||worlds.data?.[0]
  async function generate(c:Config) {
    const w=await api<World>('/worlds/generate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config:c})})
    setSelected(w.world_id);setRevision(v=>v+1);setSection('Neural World')
  }
  return <div className="app-shell">
    <aside className="sidebar"><div className="brand"><div className="brand-mark">⌬</div><div><strong>Neural World</strong><small>RESEARCH LABORATORY</small></div></div>
      <div className="nav-label">WORKSPACE</div>
      <nav>{sections.map((s,i)=><button key={s} className={section===s?'nav active':'nav'} onClick={()=>navigate(s)}>
        <span className="nav-icon">{symbols[i]}</span>{s}{i>4&&<span className="nav-dot"/>}</button>)}</nav>
      <div className="sidebar-foot"><span className="status-dot"/> Local research workspace</div>
    </aside>
    <main><header className="topbar"><div>Workspace <span>/</span> <strong>{section}</strong></div><Badge tone="teal">Increment 08</Badge></header>
      <div className="content">
      <div className="page-title"><div className="eyebrow">NEUROSCIENCE PLATFORM</div><h1>{section==='Observations'?'Real Observations Lab':section==='Environment'?'Longitudinal Environment Lab':section==='Interventions'?'Intervention Laboratory':section}</h1>
        <p>{({
          'Overview':'Scientific data coverage and reproducible simulation workspace.',
          'Data Sources':'Catalogue, provenance and locally imported BIDS records.',
          'Participants':'Explore individual records and longitudinal session coverage.',
          'Brain Atlas':'Browse the documented Schaefer cortical parcel subset.',
          'Neural World':'Inspect simulated connectivity and region-level dynamics.',
          'Observations':'Explore recorded signals, quality and processing provenance.',
          'Environment':'Inspect and advance persistent synthetic neuroscience scenarios.',
          'Interventions':'Compare matched synthetic intervention and control branches.'
          ,'Scientific Evidence':'Trace scientific sources, evidence, hypotheses and claims through a persistent graph.',
          'Scientific Analysis':'Process observations, inspect uncertainty, and compare reproducible scientific estimates.',
          'Investigator':'Plan, execute and audit evidence-backed scientific investigations.',
          'Scientific Reasoning':'Compare competing explanations, uncertainty and scientific revisions.',
          'Active Investigation':'Choose and execute the next informative synthetic experiment within explicit budgets.',
          'Reports':'Review and export persisted research reports.'
        } as Record<string,string>)[section]||'Planned research capability.'}</p></div>
      {section==='Overview'&&<>
        <div className="metrics">
          <div><small>Catalogue datasets</small><strong>{datasets.data?.length??'—'}</strong><span>Registered sources</span></div>
          <div><small>Loaded participants</small><strong>{people.data?.length??'—'}</strong><span>Local and synthetic records</span></div>
          <div><small>Simulated worlds</small><strong>{worlds.data?.length??'—'}</strong><span>Persisted configurations</span></div>
        </div>
        <div className="two-col"><Panel title="World configuration" eyebrow="SIMULATOR"><ConfigForm onGenerate={generate}/></Panel>
          <Panel title="Reproducibility" eyebrow="LATEST WORLD">{world?<div className="detail-list">
            <div><span>World</span><code>{world.world_id}</code></div><div><span>Generator</span><strong>{world.generator_version}</strong></div>
            <div><span>Root seed</span><strong>{world.config.seed}</strong></div><div><span>Graph seed</span><strong>{world.graph_seed}</strong></div>
            <div><span>Dynamics seed</span><strong>{world.latent_dynamics_seed}</strong></div>
            <button onClick={()=>setSection('Neural World')}>Inspect world →</button></div>:<State error={worlds.error}>No worlds generated yet.</State>}</Panel></div>
        <Panel title="Source coverage" eyebrow="CATALOGUE">{datasets.data?<div className="table-wrap"><table><thead><tr><th>Dataset</th><th>Modalities</th><th>Participants</th><th>Status</th></tr></thead>
          <tbody>{datasets.data.map(d=><tr key={d.dataset_id}><td>{d.dataset_id}</td><td>{d.modalities.join(', ')}</td><td>{d.participant_count??'Unknown'}</td><td><Badge>{d.ingestion_status}</Badge></td></tr>)}</tbody></table></div>:<State error={datasets.error}/>}</Panel>
      </>}
      {section==='Data Sources'&&<Sources revision={revision}/>}
      {section==='Participants'&&<Participants key={focus} revision={revision} focus={focus}/>}
      {section==='Brain Atlas'&&<Atlas/>}
      {section==='Observations'&&<ObservationLab key={focus} focus={focus}/>}
      {section==='Scientific Analysis'&&<ScientificAnalysisLab key={focus} focus={focus}/>}
      {section==='Scientific Evidence'&&<ScientificEvidenceLab key={focus} focusId={focus} onReasoning={id=>navigate('Scientific Reasoning',id)}/>}
      {section==='Scientific Reasoning'&&<ScientificReasoningLab key={focus} focus={focus} onNavigate={navigate}/>}
      {section==='Active Investigation'&&<ActiveInvestigationLab/>}
      {(section==='Environment'||section==='Interventions')&&<EnvironmentLab key={section+focus} focus={focus} interventionFirst={section==='Interventions'}/>}
      {(section==='Investigator'||section==='Reports')&&<InvestigatorLab key={section} reportMode={section==='Reports'} onNavigate={navigate}/>}
      {section==='Neural World'&&(world?<WorldView key={world.world_id} world={world} worlds={worlds.data||[]} onSelect={setSelected}/>:<Panel title="Generate a world"><ConfigForm onGenerate={generate}/></Panel>)}
      {section==='Evaluation'&&<EvaluationLab key={revision}/>}
      {section==='Benchmark'&&<BenchmarkLab key={revision}/>}
      </div>
    </main>
  </div>
}
function Sources({revision}:{revision:number}) {
  const {data,error}=useResource<Dataset[]>('/datasets',revision)
  const [selected,setSelected]=useState('')
  const id=selected||data?.[0]?.dataset_id
  const detail=useResource<Dataset>(id?'/datasets/'+id:null,revision)
  if(!data)return <State error={error}/>
  return <div className="split"><Panel title="Dataset catalogue">{data.map(d=><button key={d.dataset_id}
    className={'list-item '+(id===d.dataset_id?'chosen':'')} onClick={()=>setSelected(d.dataset_id)}>
    <strong>{d.dataset_id}</strong><span>{d.dataset_name}</span><small>{d.source_repository} · v{d.version}</small></button>)}</Panel>
    <Panel title="Dataset metadata" eyebrow="PROVENANCE">{detail.data?<><h3>{detail.data.dataset_name}</h3>
      <div className="detail-list">{[['Version',detail.data.version],['Licence',detail.data.licence],['DOI',detail.data.doi||'Unavailable'],
        ['Modalities',detail.data.modalities.join(', ')],['Status',detail.data.ingestion_status],['Citation',detail.data.citation]].map(([a,b])=><div key={a}><span>{a}</span><strong>{b}</strong></div>)}</div>
      <a href={detail.data.source_uri} target="_blank" rel="noreferrer">Open source catalogue ↗</a>
      <h3>BIDS recording references</h3>{detail.data.files?.length?<div className="file-list">{detail.data.files.map(f=><div key={f.path}>{f.path}</div>)}</div>:<State>No local recording references imported.</State>}</>:<State error={detail.error}/>}</Panel></div>
}
function Participants({revision,focus=''}:{revision:number;focus?:string}) {
  const {data,error}=useResource<Participant[]>('/participants',revision)
  const [search,setSearch]=useState(''),[cohort,setCohort]=useState(''),[selected,setSelected]=useState(focus)
  if(!data)return <State error={error}/>
  const filtered=data.filter(p=>p.participant_id.toLowerCase().includes(search.toLowerCase())&&(!cohort||p.cohort_id===cohort))
  const p=filtered.find(x=>x.participant_id===selected)||filtered[0]
  return <><div className="filters"><label>Search participant<input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Participant ID"/></label>
    <label>Cohort<select value={cohort} onChange={e=>setCohort(e.target.value)}><option value="">All cohorts</option>
      {[...new Set(data.map(x=>x.cohort_id))].map(c=><option key={c}>{c}</option>)}</select></label></div>
    <div className="split"><Panel title="Participant coverage"><div className="table-wrap"><table><thead><tr><th>Participant</th><th>Origin</th><th>Sessions</th></tr></thead>
      <tbody>{filtered.map(x=><tr key={x.participant_id} className={p===x?'selected-row':''}><td><button className="text-btn" onClick={()=>setSelected(x.participant_id)}>{x.participant_id}</button></td>
        <td><Badge>{x.origin}</Badge></td><td><div className="session-cells">{x.sessions.map(s=><span key={s.session_id}>{s.session_number}</span>)}</div></td></tr>)}</tbody></table></div>
      {!filtered.length&&<State>No matching participants.</State>}</Panel>
      <Panel title="Participant detail">{p?<div className="detail-list"><div><span>ID</span><strong>{p.participant_id}</strong></div>
        <div><span>Source ID</span><strong>{p.source_participant_id}</strong></div><div><span>Origin</span><Badge>{p.origin}</Badge></div>
        {p.sessions.map(s=><div key={s.session_id}><span>Session {s.session_number}</span><strong>{s.session_id}</strong></div>)}</div>:<State>Select a participant.</State>}</Panel></div></>
}
function Atlas() {
  const {data,error}=useResource<Region[]>('/atlas/regions')
  const [hem,setHem]=useState(''),[net,setNet]=useState(''),[selected,setSelected]=useState('')
  if(!data)return <State error={error}/>
  const filtered=data.filter(r=>(!hem||r.hemisphere===hem)&&(!net||r.network===net))
  const r=filtered.find(x=>x.region_id===selected)||filtered[0]
  const groups=[...new Set(filtered.map(x=>x.parent_region_id))]
  return <><div className="filters"><label>Hemisphere<select value={hem} onChange={e=>setHem(e.target.value)}><option value="">Both</option><option value="L">Left</option><option value="R">Right</option></select></label>
    <label>Network<select value={net} onChange={e=>setNet(e.target.value)}><option value="">All networks</option>{[...new Set(data.map(x=>x.network))].map(n=><option key={n}>{n}</option>)}</select></label></div>
    <div className="split"><Panel title="Region hierarchy" eyebrow="SCHAEFER 2018">{groups.map(g=><div className="tree-group" key={g}>
      <h3>{g.includes(':LH:')?'Left':'Right'} · {g.split(':')[2]}</h3>{filtered.filter(x=>x.parent_region_id===g).map(x=><button key={x.region_id}
        className={'list-item '+(r===x?'chosen':'')} onClick={()=>setSelected(x.region_id)}>{x.canonical_name}</button>)}</div>)}</Panel>
    <Panel title="Region detail">{r?<div className="detail-list">{[['Identifier',r.region_id],['Label',r.canonical_name],['Network',r.network],['Atlas version',r.atlas_version],
      ['Centroid',r.coordinates?.join(', ')||'Unavailable'],['Space',r.coordinate_space||'Unavailable']].map(([a,b])=><div key={a}><span>{a}</span><strong>{b}</strong></div>)}</div>:<State>No matching regions.</State>}</Panel></div></>
}
function WorldView({world:w,worlds,onSelect}:{world:World;worlds:World[];onSelect:(id:string)=>void}) {
  const [p,setP]=useState(1),[s,setS]=useState(1),[tab,setTab]=useState('Structural')
  const base='/worlds/'+w.world_id+'/'
  const query='?participant='+p+'&session='+s
  const structure=useResource<Matrix>(base+'structure'+query)
  const effective=useResource<Matrix>(base+'effective-connectivity'+query)
  const activity=useResource<Matrix>(base+'latent-activity'+query)
  const current=tab==='Structural'?structure:tab==='Effective'?effective:tab==='Matrix'?effective:activity
  return <><div className="notice"><strong>Simulator ground truth</strong><span>Inspection only · Synthetic region-level dynamics</span></div>
    <div className="filters"><label>World<select value={w.world_id} onChange={e=>onSelect(e.target.value)}>{worlds.map(x=><option key={x.world_id}>{x.world_id}</option>)}</select></label>
      <label>Participant<select value={p} onChange={e=>setP(+e.target.value)}>{Array.from({length:w.config.participants},(_,i)=><option key={i} value={i+1}>P{i+1}</option>)}</select></label>
      <label>Session<select value={s} onChange={e=>setS(+e.target.value)}>{Array.from({length:w.config.sessions},(_,i)=><option key={i} value={i+1}>S{i+1}</option>)}</select></label></div>
    <Panel title="World inspection" action={<Badge tone="amber">Ground truth</Badge>}>
      <div className="tabs">{['Structural','Effective','Matrix','Activity'].map(t=><button className={tab===t?'chosen':''} key={t} onClick={()=>setTab(t)}>{t}</button>)}</div>
      {current.data?(tab==='Activity'?<Heatmap matrix={current.data}/>:tab==='Matrix'?<Adjacency matrix={current.data}/>:<Connectivity matrix={current.data} directed={tab==='Effective'}/>):<State error={current.error}/>}
      <div className="legend"><span><i className="teal-dot"/> {tab==='Structural'?'Undirected weight':'Positive value'}</span>{tab!=='Structural'&&<span><i className="amber-dot"/> Negative value</span>}</div>
    </Panel>
    <Panel title="Generation record" eyebrow="REPRODUCIBILITY"><div className="detail-list">
      {Object.entries(w.config).map(([k,v])=><div key={k}><span>{k.replaceAll('_',' ')}</span><strong>{v}</strong></div>)}
      <div><span>Spectral radius</span><strong>{w.descriptors[p-1].spectral_radii[s-1]?.toFixed(4)??'Not yet simulated'}</strong></div>
    </div></Panel></>
}
createRoot(document.getElementById('root')!).render(<App/>)

