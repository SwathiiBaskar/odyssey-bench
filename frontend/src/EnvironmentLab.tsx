import { useEffect, useState, type ReactNode, type FormEvent } from 'react'
import { api, defaultConfig, type Matrix, type Region } from './types'
import { Adjacency, Connectivity } from './charts'

type LongConfig = typeof defaultConfig & {participant_variation:number;session_evolution:number;
  measurement_noise:number;drift_per_tick:number;dropout_probability:number;missingness:string}
type World = {world_id:string;config:LongConfig;clock:number;snapshot_id:string;events:Event[]}
type Event = {event_id:string;event_type:string;category:string;target_id:string;effective_time:number;
  event_priority:number;execution_status:string;event_parameters:Record<string,unknown>;execution_result:unknown}
type Session = {participant_id:string;session_id:string;session_index:number;start:number;end:number;
  status:string;modalities:Record<string,string>;event_ids:string[]}
type Timeline = {clock:number;total_ticks:number;sessions:Session[];events:Event[]}
type Person = {participant_id:string;available:boolean;withdrawn:boolean;last_observed_session:number;
  process_noise_scale:number;measurement_scale:number;intervention_sensitivity:number;spectral_radius:number}
type Obs = {observation_id:string;participant_id:string;session_index:number;modality:string;status:string;
  quality:{missing_cells:number};acquisition_configuration:Record<string,unknown>}
type Resource = {resource:string;requested:number;available:number;deficit:number;status:string;time:number}
type Resources = {budgets:Record<string,{initial:number;used:number;remaining:number}>;history:Resource[]}
type Comparison = {comparison_id:string;region_ids:string[];horizon:number;participant_id:string;
  request:{onset:number};observation_ids:Record<string,string>}
type Branches = Comparison & {time:number[];branches:Record<string,(number|null)[][]>}
const tabs=['Overview','Timeline','Participants','Activity','Connectivity','Acquisition','Events','Interventions','Resources']
const eventTypes=['connectivity_change','neural_input','persistent_dynamics','temporary_perturbation',
  'participant_change','protocol_change','tr_change','resolution_change','gain_change','noise_change','sensor_drift',
  'channel_dropout','modality_change','missing_session','participant_dropout','temporary_unavailable','missing_modality',
  'partial_acquisition','corrupted_observation','truncated_recording','missing_segment','corrupted_metadata',
  'invalid_configuration','channel_order_mismatch','acquisition_exhausted','storage_exhausted','processing_exhausted',
  'tool_failure','timeout','partial_tool_result']

function useGet<T>(path:string|null,revision:number) {
  const [data,setData]=useState<T|null>(null),[error,setError]=useState('')
  useEffect(()=>{
    let live=true
    setData(null);setError('')
    if(path) api<T>(path).then(v=>{if(live)setData(v)}).catch(e=>{if(live)setError(String(e))})
    return ()=>{live=false}
  },[path,revision])
  return {data,error}
}
function Panel({title,children}:{title:string;children:ReactNode}) {
  return <section className="panel"><div className="panel-head"><h2>{title}</h2></div>{children}</section>
}
function Select({label,value,options,onChange}:{label:string;value:string;options:{value:string;label:string}[];
  onChange:(v:string)=>void}) {
  return <label>{label}<select value={value} onChange={e=>onChange(e.target.value)}>
    {options.map(o=><option key={o.value} value={o.value}>{o.label}</option>)}</select></label>
}
const opts=(v:string[])=>v.map(x=>({value:x,label:x.replaceAll('_',' ')}))
const pretty=(x:unknown)=>JSON.stringify(x,null,2)
function Json({value}:{value:unknown}) {return <pre className="metadata-view">{pretty(value)}</pre>}
function Note({children}:{children:ReactNode}) {return <div className="state">{children}</div>}
function NumberField({label,value,onChange,min=0,max=16000,step=1}:{label:string;value:number;
  onChange:(v:number)=>void;min?:number;max?:number;step?:number}) {
  return <label>{label}<input type="number" min={min} max={max} step={step} value={value}
    onChange={e=>onChange(Number(e.target.value))}/></label>
}
function SignalLines({series,time,labels,onset,markers=[]}:{series:Record<string,(number|null)[][]>;time:number[];
  labels:string[];onset?:number;markers?:{time:number;label:string}[]}) {
  const palette=['#24676a','#b16a35','#607ca4','#89668e']
  const all=Object.values(series).flat(2).filter((v):v is number=>v!==null&&Number.isFinite(v))
  if(!all.length)return <Note>No usable observations in this window.</Note>
  const lo=Math.min(...all),hi=Math.max(...all),span=hi-lo||1
  const x=(i:number)=>60+650*(time[i]-time[0])/(time.at(-1)!-time[0]||1)
  const y=(v:number)=>220-190*(v-lo)/span
  return <><svg className="signal-plot" viewBox="0 0 740 260" role="img" aria-label="Matched simulated signal trajectories">
    {[0,1,2,3,4].map(i=><g key={i}><line x1="60" x2="710" y1={30+i*47.5} y2={30+i*47.5} stroke="#d6dfda"/>
      <text x="55" y={34+i*47.5} textAnchor="end" fontSize="10">{(hi-i*span/4).toFixed(2)}</text></g>)}
    {onset!==undefined&&time.includes(onset)&&<line x1={x(time.indexOf(onset))} x2={x(time.indexOf(onset))}
      y1="25" y2="220" stroke="#a6602a" strokeDasharray="4 3"/>}
    {markers.filter(m=>time.includes(m.time)).map((m,i)=><line key={i} x1={x(time.indexOf(m.time))}
      x2={x(time.indexOf(m.time))} y1="25" y2="220" stroke="#a6602a" strokeDasharray="3 3">
      <title>{m.label} · tick {m.time}</title></line>)}
    {Object.entries(series).map(([name,rows],j)=>{
      let d='',connected=false
      rows.forEach((row,i)=>{const v=row[0];if(v===null){connected=false;return}
        d+=(connected?' L':' M')+x(i)+' '+y(v);connected=true})
      return <path key={name} d={d} fill="none" stroke={palette[j%4]} strokeWidth="1.6"/>
    })}
    <text x="60" y="246" fontSize="11">Tick {time[0]}</text>
    <text x="710" y="246" textAnchor="end" fontSize="11">Tick {time.at(-1)}</text>
  </svg><div className="legend">{Object.keys(series).map((n,i)=><span key={n}>
    <i style={{background:palette[i%4]}}/> {n}</span>)}<span>{labels.join(', ')} · arbitrary units</span></div></>
}

function ComparisonPlot({data}:{data:Branches}) {
  const [index,setIndex]=useState(0)
  const series=Object.fromEntries(Object.entries(data.branches).map(([name,rows])=>
    [name,rows.map(row=>[row[index]??null])]))
  const mean=(values:(number|null)[])=>{
    const valid=values.filter((v):v is number=>v!==null&&Number.isFinite(v))
    return valid.length?valid.reduce((a,b)=>a+b,0)/valid.length:null
  }
  const effects=Object.entries(series).map(([name,rows])=>{
    const before=mean(rows.filter((_,i)=>data.time[i]<data.request.onset).map(r=>r[0]))
    const after=mean(rows.filter((_,i)=>data.time[i]>=data.request.onset).map(r=>r[0]))
    return {name,before,after}
  })
  const baseline=effects.find(v=>v.name==='baseline')?.after
  const fmt=(n:number|null)=>n===null?'Unavailable':n.toFixed(4)
  return <><Select label="Comparison region" value={String(index)}
    options={data.region_ids.map((r,i)=>({value:String(i),label:r}))} onChange={v=>setIndex(+v)}/>
    <SignalLines series={series} time={data.time} labels={[data.region_ids[index]]} onset={data.request.onset}/>
    <h3>Window means · arbitrary units</h3>
    <table className="effect-table"><thead><tr><th>Branch</th><th>Pre onset</th><th>Post onset</th>
      <th>Post difference from baseline</th></tr></thead><tbody>{effects.map(v=><tr key={v.name}>
      <td>{v.name}</td><td>{fmt(v.before)}</td><td>{fmt(v.after)}</td>
      <td>{fmt(v.after===null||baseline==null?null:v.after-baseline)}</td></tr>)}</tbody></table>
    <p className="chart-note">One matched simulation per branch. No uncertainty band is estimated.</p>
  </>
}
function ActivityMap({matrix,selected,onSelect}:{matrix:Matrix;selected:string;onSelect:(s:string)=>void}) {
  const [hover,setHover]=useState('')
  const canvas=(el:HTMLCanvasElement|null)=>{
    const ctx=el?.getContext('2d')
    if(!ctx)return
    const max=Math.max(.001,...matrix.values.map(r=>Math.max(...r.filter(v=>v!==null).map(Math.abs))))
    matrix.values.forEach((row,y)=>row.forEach((v,x)=>{
      const t=Math.min(1,Math.abs(v)/max),base=v>=0?[35,103,106]:[174,99,44]
      ctx.fillStyle=v===null?'#cbd2ce':'rgb('+base.map(c=>Math.round(247+(c-247)*t)).join(',')+')'
      ctx.fillRect(x,y,1,1)
    }))
  }
  return <><canvas className="heatmap" width={matrix.values[0]?.length||1} height={matrix.values.length}
    ref={canvas} aria-label="Simulated region activity heatmap" onMouseMove={e=>{
      const r=e.currentTarget.getBoundingClientRect()
      const i=Math.min(matrix.values.length-1,Math.floor((e.clientY-r.top)/r.height*matrix.values.length))
      const j=Math.min(matrix.values[0].length-1,Math.floor((e.clientX-r.left)/r.width*matrix.values[0].length))
      setHover(matrix.region_ids[i]+' · tick '+j+' · '+(matrix.values[i][j]?.toFixed(3)??'missing'))
    }} onClick={e=>{const r=e.currentTarget.getBoundingClientRect()
      onSelect(matrix.region_ids[Math.min(matrix.region_ids.length-1,
        Math.floor((e.clientY-r.top)/r.height*matrix.region_ids.length))])}}/>
    <p className="chart-note">{hover||'Rows are regions. Columns are simulation ticks. Select a row to inspect.'}</p>
    <p className="chart-note">Selected {selected} · synthetic latent units</p></>
}

export function EnvironmentLab({interventionFirst=false,focus=''}:{interventionFirst?:boolean;focus?:string}) {
  const [revision,setRevision]=useState(0),[wid,setWid]=useState(''),[tab,setTab]=useState(interventionFirst?'Interventions':'Overview')
  const [error,setError]=useState(''),[busy,setBusy]=useState(false)
  const worlds=useGet<World[]>('/longitudinal/worlds',revision)
  useEffect(()=>{
    const w=worlds.data?.find(x=>focus.startsWith(x.world_id+'-p'))
    const match=focus.match(/-p(\d+)-s(\d+)$/)
    if(w&&match) {setWid(w.world_id);setP(Number(match[1]));setS(Number(match[2]));setTab('Acquisition')}
  },[focus,worlds.data])
  const world=worlds.data?.find(w=>w.world_id===wid)||worlds.data?.[0]
  const [p,setP]=useState(1),[s,setS]=useState(1),[region,setRegion]=useState('')
  const atlas=useGet<Region[]>('/atlas/regions',revision)
  const regions=(atlas.data||[]).slice(0,world?.config.regions||0).map(r=>r.region_id)
  const selectedRegion=regions.includes(region)?region:regions[0]||''
  const pid=world?world.world_id+'-p'+String(p).padStart(2,'0'):''
  const base=world?'/worlds/'+world.world_id:null
  useEffect(()=>{if(world)setEventTick(world.clock)},[world?.world_id,world?.clock]) // eslint-disable-line react-hooks/exhaustive-deps
  const timeline=useGet<Timeline>(base?base+'/timeline':null,revision)
  const people=useGet<Person[]>(base?base+'/participants':null,revision)
  const [category,setCategory]=useState(''),[search,setSearch]=useState(''),[from,setFrom]=useState(0)
  const [filterP,setFilterP]=useState('all'),[sensorIndex,setSensorIndex]=useState(0)
  const [until,setUntil]=useState(16000),[eventId,setEventId]=useState('')
  const [eventType,setEventType]=useState('gain_change'),[target,setTarget]=useState('participant')
  const [eventTick,setEventTick]=useState(0),[magnitude,setMagnitude]=useState(.2),[value,setValue]=useState(1.4)
  const [duration,setDuration]=useState(8),[mechanism,setMechanism]=useState('input')
  const [control,setControl]=useState('sham'),[controlRegion,setControlRegion]=useState('')
  const [persistent,setPersistent]=useState(false),[eventChannels,setEventChannels]=useState('E01')
  const [sourceRegion,setSourceRegion]=useState('')
  const [eventTiming,setEventTiming]=useState('tick'),[eventSession,setEventSession]=useState(2)
  const [dependency,setDependency]=useState(''),[eventReason,setEventReason]=useState('Researcher scenario')
  const [phase,setPhase]=useState('end'),[kind,setKind]=useState('effective'),[matrixView,setMatrixView]=useState('Network')
  const [mod,setMod]=useState('fMRI'),[cmpId,setCmpId]=useState(''),[sampleStart,setSampleStart]=useState(0)
  const [seed,setSeed]=useState(42),[count,setCount]=useState(4),[sessions,setSessions]=useState(3)
  const [steps,setSteps]=useState(160),[missing,setMissing]=useState(0),[missingness,setMissingness]=useState('MCAR')
  const [budget,setBudget]=useState(1000)
  const [selectedRegions,setSelectedRegions]=useState<string[]>([])
  const chosen=selectedRegions.filter(r=>regions.includes(r))
  const targets=chosen.length?chosen:selectedRegion?[selectedRegion]:[]
  const ev=useGet<Event[]>(base?base+'/events?category='+encodeURIComponent(category)+'&search='+encodeURIComponent(search)+
    '&start='+from+'&stop='+until:null,revision)
  const configs=useGet<{changes:unknown[];observations:Obs[]}>(base?base+'/acquisition-configurations':null,revision)
  const quality=useGet<Obs[]>(base?base+'/quality-history':null,revision)
  const resource=useGet<Resources>(base?base+'/resources':null,revision)
  const failures=useGet<unknown>(base?base+'/failures':null,revision)
  const comparisons=useGet<Comparison[]>(base?base+'/counterfactual-comparisons':null,revision)
  const comparison=comparisons.data?.find(c=>c.comparison_id===cmpId)||comparisons.data?.at(-1)
  const detail=useGet<Branches>(base&&comparison?base+'/counterfactual-comparisons/'+comparison.comparison_id+
    '?start='+sampleStart:null,revision)
  const completed=!!world&&s*world.config.time_steps<=world.clock
  const started=!!world&&(s-1)*world.config.time_steps<world.clock
  const act=useGet<Matrix>(base&&started&&tab==='Activity'?base+'/inspection/activity?participant='+p+'&session='+s:null,revision)
  const conn=useGet<Matrix>(base&&started&&tab==='Connectivity'?base+'/inspection/connectivity?participant='+p+
    '&session='+s+'&kind='+kind+'&phase='+phase:null,revision)
  const participant=people.data?.find(v=>v.participant_id===pid)
  const personTimeline=useGet<Timeline & {observations:Obs[]}>(base&&tab==='Participants'?
    base+'/participants/'+pid+'/timeline':null,revision)
  const selectedObs=quality.data?.find(o=>o.participant_id===pid&&o.session_index===s&&o.modality===mod)
  const sensor=useGet<{values:(number|null)[][];time:number[];metadata:{channel_ids?:string[];region_ids?:string[]}}>(
    selectedObs&&tab==='Acquisition'?'/simulated-observations/'+selectedObs.observation_id:null,revision)
  const selectedEvent=ev.data?.find(e=>e.event_id===eventId)||ev.data?.[0]
  async function action(fn:()=>Promise<unknown>) {
    setBusy(true);setError('')
    try {await fn();setRevision(v=>v+1)} catch(e){setError(String(e))} finally{setBusy(false)}
  }
  const post=(path:string,body:unknown)=>api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
  function create(e:FormEvent) {
    e.preventDefault()
    void action(async()=>{
      const w=await post('/worlds/longitudinal',{config:{...defaultConfig,seed,participants:count,sessions,
        time_steps:steps,dropout_probability:missing,missingness,budgets:{acquisition:budget,
          processing:budget,storage:budget,observations:budget,experiments:100,tools:100}},
        demo_schedule:true,initial_sessions:1}) as World
      setWid(w.world_id);setP(1);setS(1);setTab('Overview');setEventTick(w.clock)
    })
  }
  function schedule(e:FormEvent) {
    e.preventDefault();if(!base)return
    void action(()=>post(base+'/events',{event_type:eventType,target_type:target,
      target_id:target==='cohort'?world?.world_id:pid,scheduled_time:eventTick,timing:eventTiming,
      session_index:eventTiming==='before_session'||eventTiming==='after_session'?eventSession:null,
      depends_on:eventTiming==='consequence'?dependency:null,
      parameters:{region_ids:targets,source_region_ids:sourceRegion?[sourceRegion]:[],modality:mod,magnitude,value,duration,reason:eventReason,
        channels:eventChannels.split(',').map(x=>x.trim()).filter(Boolean)}}))
  }
  function intervene(e:FormEvent) {
    e.preventDefault();if(!base)return
    void action(async()=>{
      const res=await post(base+'/interventions',{target_id:target==='cohort'?world?.world_id:pid,
        region_ids:targets,source_region_ids:mechanism==='connectivity'&&sourceRegion?[sourceRegion]:[],
        control_region_ids:control==='non_target'?[controlRegion||regions.find(r=>!targets.includes(r))]:[],
        onset:eventTick,duration,magnitude,mechanism,control,persistent}) as {comparison:Comparison}
      setCmpId(res.comparison.comparison_id);setSampleStart(0)
    })
  }
  const pOptions=world?Array.from({length:world.config.participants},(_,i)=>({value:String(i+1),
    label:'Participant '+(i+1)})):[]
  const sOptions=world?Array.from({length:world.config.sessions},(_,i)=>({value:String(i+1),label:'Session '+(i+1)})):[]
  const selectPerson=<><Select label="Participant" value={String(p)} options={pOptions} onChange={v=>setP(+v)}/>
    <Select label="Session" value={String(s)} options={sOptions} onChange={v=>setS(+v)}/></>
  const regionSelect=<Select label="Region" value={selectedRegion} options={opts(regions)} onChange={setRegion}/>
  const regionPicker=<div className="signal-select">{regions.map(r=><label key={r}><input type="checkbox"
    checked={targets.includes(r)} onChange={()=>{
      if(targets.includes(r))setSelectedRegions(targets.filter(x=>x!==r))
      else setSelectedRegions([...targets,r])
    }}/>{r}</label>)}</div>
  const worldSelect=worlds.data?.length?<Select label="Longitudinal world" value={world?.world_id||''}
    options={worlds.data.map(w=>({value:w.world_id,label:w.world_id}))} onChange={v=>{
      setWid(v);setP(1);setS(1);setCmpId('');setSelectedRegions([])
    }}/>:null
  return <>
    <div className="notice"><strong>Simulated environment</strong><span>Researcher inspection · No real participant or clinical intervention</span></div>
    <Panel title="World configuration"><form onSubmit={create}>
      <div className="filters"><NumberField label="Root seed" value={seed} onChange={setSeed} max={4294967295}/>
        <NumberField label="Participants" value={count} onChange={setCount} min={1} max={20}/>
        <NumberField label="Sessions" value={sessions} onChange={setSessions} min={1} max={8}/>
        <NumberField label="Ticks / session" value={steps} onChange={setSteps} min={16} max={2000}/>
        <NumberField label="Missing probability" value={missing} onChange={setMissing} max={1} step={.01}/>
        <Select label="Mechanism" value={missingness} options={opts(['MCAR','MAR','MNAR'])} onChange={setMissingness}/>
        <NumberField label="Resource budget" value={budget} onChange={setBudget} max={100000}/></div>
      <button className="primary" disabled={busy}>Create or retrieve scenario →</button>
    </form></Panel>
    {worlds.error&&<Note>{worlds.error}</Note>}
    {error&&<div className="state error">{error}</div>}
    {!world&&!worlds.error&&<Note>No longitudinal world yet. Create a scenario above.</Note>}
    {world&&base&&<>
      <div className="filters">{worldSelect}<button disabled={busy||world.clock>=world.config.sessions*world.config.time_steps}
        onClick={()=>void action(()=>post(base+'/advance',{}))}>Advance one session →</button>
        <button disabled={busy} onClick={()=>void action(async()=>{
          const r=await post(base+'/replay',{}) as {matches:boolean}
          setError(r.matches?'Replay matched the stored snapshot.':'Replay mismatch')
        })}>Verify replay</button><span className="badge teal">Clock {world.clock} / {world.config.sessions*world.config.time_steps}</span></div>
      <div className="tabs env-tabs">{tabs.map(t=><button key={t} className={tab===t?'chosen':''}
        onClick={()=>setTab(t)}>{t}</button>)}</div>
      {tab==='Overview'&&<Panel title="Environment overview">
        <div className="detail-list">{[
          ['World',world.world_id],['Participants',world.config.participants],
          ['Available',people.data?.filter(x=>x.available).length??'—'],
          ['Expected sessions',world.config.participants*world.config.sessions],
          ['Completed sessions',timeline.data?.sessions.filter(x=>x.status==='complete').length??'—'],
          ['Missing sessions',timeline.data?.sessions.filter(x=>['missing','dropout','withdrawn'].includes(x.status)).length??'—'],
          ['Scheduled events',world.events.filter(x=>x.execution_status==='scheduled').length],
          ['Executed events',world.events.filter(x=>x.execution_status!=='scheduled').length],
          ['Snapshot',world.snapshot_id]].map(([k,v])=><div key={k}><span>{k}</span><strong>{v}</strong></div>)}</div>
        <h3>Resource balance</h3><Json value={resource.data?.budgets||{}}/>
      </Panel>}
      {tab==='Timeline'&&<Panel title="Participant × session timeline">
        <div className="filters"><Select label="Participant filter" value={filterP}
          options={[{value:'all',label:'All'},...pOptions]} onChange={setFilterP}/>
          <Select label="Modality filter" value={mod} options={opts(['both','fMRI','EEG'])} onChange={setMod}/>
          <NumberField label="From tick" value={from} onChange={setFrom}/>
          <NumberField label="To tick" value={until} onChange={setUntil}/></div>
        <div className="timeline-grid" style={{gridTemplateColumns:'110px repeat('+world.config.sessions+', minmax(82px,1fr))'}}>
          <span>Participant</span>{sOptions.map(o=><span key={o.value}>{o.label}</span>)}
          {pOptions.filter(o=>filterP==='all'||o.value===filterP).map(o=><div className="timeline-row" key={o.value}>
            <button onClick={()=>{setP(+o.value);setTab('Participants')}}>{o.label}</button>
            {timeline.data?.sessions.filter(r=>r.participant_id===world.world_id+'-p'+String(o.value).padStart(2,'0')
              &&r.end>from&&r.start<until).map(r=><button key={r.session_id} className={'session-cell '+r.status}
              onClick={()=>{setP(+o.value);setS(r.session_index);setTab('Participants')}}>
              <strong>{r.status}</strong><small>{mod==='both'?Object.entries(r.modalities).map(([k,v])=>k+' '+v).join(' · '):
                r.modalities[mod]||'expected'}</small>{r.event_ids.length>0&&<small>{r.event_ids.length} events</small>}
            </button>)}</div>)}</div>
        <p className="chart-note">Select a session to inspect its participant. Expected, missing and withdrawn sessions remain distinct.</p>
      </Panel>}
      {tab==='Participants'&&<Panel title="Participant explorer"><div className="filters">{selectPerson}</div>
        <Json value={participant}/><h3>Session history</h3>
        {personTimeline.data?.sessions.map(r=><button key={r.session_id} className={s===r.session_index?'chosen':''}
          onClick={()=>setS(r.session_index)}>S{r.session_index} · {r.status} </button>)}
        <h3>Observations and events</h3><Json value={personTimeline.data?.observations||[]}/>
        <Json value={personTimeline.data?.events||[]}/>
      </Panel>}
      {tab==='Activity'&&<Panel title="Brain state evolution"><div className="filters">{selectPerson}{regionSelect}</div>
        {!started?<Note>Advance the clock to simulate this session.</Note>:act.error?<Note>{act.error}</Note>:
          act.data?<><ActivityMap matrix={act.data} selected={selectedRegion} onSelect={setRegion}/>
            <h3>Selected region trajectory</h3><SignalLines series={{[selectedRegion]:act.data.values[
              act.data.region_ids.indexOf(selectedRegion)]?.map(v=>[v])||[]}}
              time={Array.from({length:act.data.values[0]?.length||0},(_,i)=>i)} labels={[selectedRegion]}/></>:<Note>Loading activity…</Note>}
      </Panel>}
      {tab==='Connectivity'&&<Panel title="Connectivity evolution"><div className="filters">{selectPerson}
        <Select label="Connectivity" value={kind} options={opts(['structural','effective']).map(o=>({...o,value:o.value==='structural'?'structure':o.value}))}
          onChange={setKind}/>
        <Select label="Session phase" value={phase} options={opts(['start','end'])} onChange={setPhase}/>
        <Select label="View" value={matrixView} options={opts(['Network','Matrix'])} onChange={setMatrixView}/></div>
        {!started?<Note>Session has not started.</Note>:conn.error?<Note>{conn.error}</Note>:conn.data?
          matrixView==='Network'?<Connectivity matrix={conn.data} directed={kind==='effective'}/>:<Adjacency matrix={conn.data}/>:<Note>Loading connectivity…</Note>}
        <p className="chart-note">Researcher inspection · dimensionless {kind} weights</p>
      </Panel>}
      {tab==='Acquisition'&&<Panel title="Acquisition and sensor drift"><div className="filters">{selectPerson}
        <Select label="Modality" value={mod} options={opts(['fMRI','EEG'])} onChange={setMod}/></div>
        {selectedObs&&sensor.data?<><Select label="Signal" value={String(sensorIndex)} onChange={v=>setSensorIndex(+v)}
          options={(sensor.data.metadata.channel_ids?.length?sensor.data.metadata.channel_ids:
            sensor.data.metadata.region_ids||[]).map((v,i)=>({value:String(i),label:v}))}/>
          <SignalLines series={{[mod]:sensor.data.values.map(row=>[row[sensorIndex]??null])}}
          time={sensor.data.time} labels={[sensor.data.metadata.channel_ids?.[sensorIndex]||sensor.data.metadata.region_ids?.[sensorIndex]||'Signal']}
          markers={(configs.data?.changes as {participant_id:string;modality:string;time:number;event_id:string}[]||[])
            .filter(c=>c.participant_id===pid&&c.modality===mod)
            .map(c=>({time:c.time-(s-1)*(world?.config.time_steps||0),label:c.event_id}))}/></>:
          <Note>No observation available for this selection.</Note>}
        <h3>Configuration changes</h3><Json value={configs.data?.changes.filter(c=>
          (c as {participant_id:string}).participant_id===pid)||[]}/>
        <h3>Quality history</h3><Json value={quality.data?.filter(o=>o.participant_id===pid)||[]}/>
      </Panel>}
      {tab==='Events'&&<Panel title="Event explorer">
        <div className="filters"><Select label="Category" value={category} options={[{value:'',label:'All'},...opts([
          'biological','acquisition','availability','integrity','resource','tool','intervention','negative_control'])]} onChange={setCategory}/>
          <label>Search<input value={search} onChange={e=>setSearch(e.target.value)}/></label>
          <NumberField label="From tick" value={from} onChange={setFrom}/>
          <NumberField label="To tick" value={until} onChange={setUntil}/></div>
        <div className="event-rail">{ev.data?.map(e=><button key={e.event_id} className={selectedEvent===e?'chosen':''}
          onClick={()=>setEventId(e.event_id)}><small>Tick {e.effective_time}</small> {e.event_type} · {e.execution_status}</button>)}</div>
        <Json value={selectedEvent||{status:'No matching events'}}/>
        <h3>Schedule an event</h3><form onSubmit={schedule}><div className="filters">
          <Select label="Event type" value={eventType} options={opts(eventTypes)} onChange={setEventType}/>
          <Select label="Target scope" value={target==='cohort'?'cohort':'participant'} options={opts(['participant','cohort'])} onChange={setTarget}/>
          <Select label="Participant" value={String(p)} options={pOptions} onChange={v=>setP(+v)}/>
          <Select label="Modality" value={mod} options={opts(['fMRI','EEG','both'])} onChange={setMod}/>
          <NumberField label="Effective tick" value={eventTick} onChange={setEventTick}/>
          <NumberField label="Magnitude" value={magnitude} onChange={setMagnitude} min={-2} max={2} step={.01}/>
          <NumberField label="Configuration value" value={value} onChange={setValue} min={-10} max={20} step={.01}/>
          <NumberField label="Duration" value={duration} onChange={setDuration} min={1}/></div>
          <div className="filters"><Select label="Schedule" value={eventTiming}
            options={opts(['tick','before_session','after_session','consequence'])} onChange={setEventTiming}/>
            {(eventTiming==='before_session'||eventTiming==='after_session')&&<NumberField label="Session index"
              value={eventSession} onChange={setEventSession} min={1} max={world.config.sessions}/>}
            {eventTiming==='consequence'&&<Select label="Parent event" value={dependency}
              options={[{value:'',label:'Select event'},...world.events.map(e=>({value:e.event_id,label:e.event_id}))]}
              onChange={setDependency}/>}
            <label>Channels<input value={eventChannels} onChange={e=>setEventChannels(e.target.value)}/></label>
            {eventType==='connectivity_change'&&<Select label="Source region" value={sourceRegion}
              options={[{value:'',label:'Self coupling'},...opts(regions)]} onChange={setSourceRegion}/>}
            <label>Reason<input value={eventReason} onChange={e=>setEventReason(e.target.value)}/></label></div>
          {regionPicker}<button className="primary" disabled={busy||!targets.length||!pid}>Schedule event</button></form>
      </Panel>}
      {tab==='Interventions'&&<Panel title="Intervention and negative-control laboratory">
        <form onSubmit={intervene}><div className="filters">
          <Select label="Target scope" value={target==='cohort'?'cohort':'participant'} options={opts(['participant','cohort'])} onChange={setTarget}/>
          <Select label="Participant" value={String(p)} options={pOptions} onChange={v=>setP(+v)}/>
          <Select label="Mechanism" value={mechanism} options={opts(['input','connectivity'])} onChange={setMechanism}/>
          {mechanism==='connectivity'&&<Select label="Source region" value={sourceRegion}
            options={[{value:'',label:'Self coupling'},...opts(regions)]} onChange={setSourceRegion}/>}
          <Select label="Control" value={control} options={opts(['sham','non_target','zero'])} onChange={setControl}/>
          <NumberField label="Onset tick" value={eventTick} onChange={setEventTick}/>
          <NumberField label="Duration" value={duration} onChange={setDuration} min={1}/>
          <NumberField label="Effect magnitude" value={magnitude} onChange={setMagnitude} min={-2} max={2} step={.01}/>
          {control==='non_target'&&<Select label="Control region" value={controlRegion||regions.find(r=>!targets.includes(r))||''}
            options={opts(regions.filter(r=>!targets.includes(r)))} onChange={setControlRegion}/>}
        </div><label className="inline-check"><input type="checkbox" checked={persistent}
          onChange={e=>setPersistent(e.target.checked)}/> Persistent effect</label><h3>Target regions</h3>{regionPicker}
          <button className="primary" disabled={busy||!targets.length||!pid}>Run matched comparison and schedule</button></form>
        {comparisons.data?.length?<><h3>Stored comparisons</h3><Select label="Comparison" value={comparison?.comparison_id||''}
          options={comparisons.data.map(c=>({value:c.comparison_id,label:c.comparison_id}))} onChange={setCmpId}/>
          {detail.data&&<><p className="chart-note">Matched noise · {detail.data.participant_id} · {detail.data.region_ids[0]}</p>
            <ComparisonPlot key={detail.data.comparison_id} data={detail.data}/><div className="filters"><button onClick={()=>setSampleStart(0)}>Start</button>
              <button disabled={sampleStart+2000>=detail.data.horizon} onClick={()=>setSampleStart(sampleStart+2000)}>Next window</button></div>
            <Json value={detail.data.observation_ids}/></>}</>:<Note>No comparison has been run.</Note>}
      </Panel>}
      {tab==='Resources'&&<Panel title="Resource and reliability monitor">
        {resource.data&&<><div className="resource-timeline">{Object.entries(resource.data.budgets).map(([name,b])=>
          <div key={name}><span>{name}</span><div className="coverage-track"><i style={{width:(b.initial?100*b.used/b.initial:100)+'%'}}/></div>
            <small>{b.used.toFixed(1)} / {b.initial}</small></div>)}</div>
          <h3>Consumption sequence</h3><div className="event-rail">{resource.data.history.map((r,i)=>
            <div key={i}>Tick {r.time} · {r.resource} · {r.status} · requested {r.requested} · deficit {r.deficit}</div>)}</div></>}
        <h3>Failures and partial results</h3><Json value={failures.data||{}}/>
      </Panel>}
      {timeline.error&&<Note>{timeline.error}</Note>}
      <p className="chart-note">{completed?'Selected session completed':'Selected session incomplete'} · Snapshot {world.snapshot_id.slice(0,12)}</p>
    </>}
  </>
}
