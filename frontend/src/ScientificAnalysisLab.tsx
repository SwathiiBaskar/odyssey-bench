import { useEffect, useState, type ReactNode, type FormEvent } from 'react'
import { api } from './types'

type Observation = { observation_id:string; participant_id:string; session_id:string|null;
  session_index:number|null; modality:string; origin:string; task:string|null; world_id:string|null }
type Run = { analysis_run_id:string; input_observation_ids:string[]; participant_id:string; session_id:string|null;world_id:string|null;
  session_index:number|null; modality:string; simulated:boolean; status:string; error?:string; node_ids:string[];
  time_unit:string; input_step:number; task:string|null; task_events:{onset:number;duration:number;trial_type:string}[];
  processing:Record<string,unknown>; quality:{nodes:NodeQuality[];source_quality:Record<string,unknown>;
    spatial_review:unknown;definitions:Record<string,string>;warnings:string[];missingness:unknown};
  functional:Record<string,unknown>; effective:Record<string,unknown>; structural:Record<string,unknown>;
  latent:Record<string,unknown>; uncertainty:Record<string,unknown>; configuration:Record<string,unknown>;
  windows:{index:number;start:number;stop:number}[]; artifacts:Record<string,string>; software:Record<string,string>;
  created_at:string; method_version:string; atlas_id:string|null; atlas_version:string|null }
type NodeQuality = { id:string;coverage:number;valid_samples:number;sd:number|null;flat:boolean;
  high_amplitude_samples?:number;band_power_v2?:Record<string,number|null>;line_power_fraction?:Record<string,number|null> }
type SignalData = {time:number[];values:(number|null)[][];node_ids:string[];time_unit:string;units:string}
type MatrixData = {weights?:(number|null)[][];counts?:number[][];low?:(number|null)[][];
  high?:(number|null)[][];se?:(number|null)[][];support?:(number|null)[][];node_ids?:string[];
  model?:Record<string,unknown>;status?:string}
type Latent = {status:string;state?:(number|null)[];variance?:number[];prediction_variance?:number[];
  residual?:(number|null)[];time?:number[];model:Record<string,unknown>}
type Spectrum = {status:string;frequency_hz?:number[];power_v2_per_hz?:number[];reason?:string}
type Timeline = {sample_index:number[];valid_fraction:number[];source_status?:string[];source_dvars?:(number|null)[];
  framewise_displacement_mm?:(number|null)[]}
type Capabilities = {observations:Observation[];method_version:string;functional:Record<string,string[]>}
const tabs=['Overview','Signals','Quality','States','Functional','Structural','Effective','Uncertainty','Longitudinal']
const base='/analysis/runs/'
const fmt=(v:number|null|undefined)=>v==null?'Unavailable':Math.abs(v)>0&&Math.abs(v)<.001?v.toExponential(2):v.toFixed(3)
const label=(v:string)=>v.replaceAll('_',' ')
function useGet<T>(path:string|null) {
  const [data,setData]=useState<T|null>(null),[error,setError]=useState('')
  useEffect(()=>{
    let active=true
    setData(null);setError('')
    if(path) api<T>(path).then(d=>{if(active)setData(d)}).catch(e=>{if(active)setError(String(e))})
    return ()=>{active=false}
  },[path])
  return {data,error}
}
function Panel({title,children}:{title:string;children:ReactNode}) {
  return <section className="panel"><div className="panel-head"><h2>{title}</h2></div>{children}</section>
}
function Note({children}:{children:ReactNode}) {return <div className="state">{children}</div>}
function Json({value}:{value:unknown}) {return <pre className="metadata-view">{JSON.stringify(value,null,2)}</pre>}
function Select({name,value,options,change}:{name:string;value:string;options:{value:string;label:string}[];change:(v:string)=>void}) {
  return <label>{name}<select value={value} onChange={e=>change(e.target.value)}>
    {options.map(o=><option key={o.value} value={o.value}>{o.label}</option>)}</select></label>
}
const options=(items:string[])=>items.map(v=>({value:v,label:label(v)}))
const jsonPost=(body:unknown)=>({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})

export function ScientificAnalysisLab({focus=''}:{focus?:string}) {
  const [revision,setRevision]=useState(0),[obs,setObs]=useState(''),[selected,setSelected]=useState(focus)
  const [tab,setTab]=useState('Overview'),[busy,setBusy]=useState(false),[error,setError]=useState('')
  const [method,setMethod]=useState('auto'),[bootstrap,setBootstrap]=useState(40)
  const [task,setTask]=useState(true),[motion,setMotion]=useState(true),[latent,setLatent]=useState(true)
  const [low,setLow]=useState(8),[high,setHigh]=useState(13),[window,setWindow]=useState('')
  const [advanced,setAdvanced]=useState({detrend:true,standardize:false,effective:true,reference:'source',
    boldHigh:'',boldLow:'',eegHigh:'1',eegLow:'45',notch:'',resample:'',seed:'42',block:'8',
    lag:'2',ridge:'1',transition:'0.8',processVariance:'0.05',measurementVariance:'0.05'})
  const update=(key:keyof typeof advanced,value:string|boolean)=>setAdvanced(v=>({...v,[key]:value}))
  const numberField=(key:keyof typeof advanced,title:string,min:number,step='any')=><label key={key}>{title}
    <input type="number" min={min} step={step} value={String(advanced[key])} onChange={e=>update(key,e.target.value)}/></label>
  const cap=useGet<Capabilities>('/analysis/capabilities?revision='+revision)
  const list=useGet<Run[]>('/analysis/runs?revision='+revision)
  const detail=useGet<Run>(selected?base+selected:null)
  const observation=cap.data?.observations.find(o=>o.observation_id===obs)
  async function launch(e:FormEvent) {
    e.preventDefault()
    if(!obs)return
    setBusy(true);setError('')
    try {
      const config={functional:method,bootstrap,task_regression:task,motion_regression:motion,latent,
        band_low:low,band_high:high,detrend:advanced.detrend,standardize:advanced.standardize,
        effective:advanced.effective,seed:Number(advanced.seed),block_size:Number(advanced.block),
        max_lag:Number(advanced.lag),ridge:Number(advanced.ridge),assumed_transition:Number(advanced.transition),
        process_variance:Number(advanced.processVariance),measurement_variance:Number(advanced.measurementVariance),
        bold_high_pass:advanced.boldHigh?Number(advanced.boldHigh):null,bold_low_pass:advanced.boldLow?Number(advanced.boldLow):null,
        eeg_high_pass:advanced.eegHigh?Number(advanced.eegHigh):null,eeg_low_pass:advanced.eegLow?Number(advanced.eegLow):null,
        eeg_notch:advanced.notch?Number(advanced.notch):null,eeg_resample:advanced.resample?Number(advanced.resample):null,
        eeg_reference:advanced.reference,...(window?{window_seconds:Number(window)}:{})}
      const run=await api<Run>(base.slice(0,-1),jsonPost({observation_id:obs,config}))
      setSelected(run.analysis_run_id);setRevision(v=>v+1);setTab('Overview')
      if(run.status==='FAILED')setError(run.error||'Analysis failed')
    } catch(e) {setError(String(e))} finally {setBusy(false)}
  }
  return <>
    <div className="notice"><strong>Scientific Analysis Lab</strong><span>Independent observations · Versioned derivatives · Explicit uncertainty</span></div>
    <div className="metrics">
      <div><small>Available observations</small><strong>{cap.data?.observations.length??'—'}</strong><span>Real and synthetic</span></div>
      <div><small>Completed runs</small><strong>{list.data?.filter(r=>r.status.startsWith('COMPLETED')).length??'—'}</strong><span>Persisted estimates</span></div>
      <div><small>Failed runs</small><strong>{list.data?.filter(r=>r.status==='FAILED').length??'—'}</strong><span>Method {cap.data?.method_version||'—'}</span></div>
    </div>
    <Panel title="Launch an analysis">
      {cap.error&&<Note>{cap.error}</Note>}
      <form onSubmit={launch}>
        <div className="analysis-form">
          <Select name="Source observation" value={obs} change={v=>{setObs(v);setMethod('auto');setWindow('')}} options={[
            {value:'',label:'Select an observation'},...(cap.data?.observations||[]).map(o=>({value:o.observation_id,
              label:[o.modality,o.participant_id,o.session_id,o.task,o.origin,o.observation_id].filter(Boolean).join(' · ')}))]}/>
          <Select name="Functional method" value={method} change={setMethod} options={options(
            observation?.modality==='EEG'&&!observation.observation_id.startsWith('sim-')?['auto','imag_coherence','none']:
              ['auto','pearson','spearman','partial','none'])}/>
          <label>Bootstrap replicates<input type="number" min="0" max="200" value={bootstrap} onChange={e=>setBootstrap(+e.target.value)}/></label>
          <label>Window seconds, optional<input type="number" min="1" step="any" value={window} onChange={e=>setWindow(e.target.value)}/></label>
          {observation?.modality==='EEG'&&<><label>Band lower Hz<input type="number" min="0.1" step="any" value={low} onChange={e=>setLow(+e.target.value)}/></label>
            <label>Band upper Hz<input type="number" min="0.1" step="any" value={high} onChange={e=>setHigh(+e.target.value)}/></label></>}
        </div>
        <div className="analysis-checks">
          <label className="inline-check"><input type="checkbox" checked={task} onChange={e=>setTask(e.target.checked)}/> Task regression</label>
          <label className="inline-check"><input type="checkbox" checked={motion} onChange={e=>setMotion(e.target.checked)}/> Motion regression</label>
          <label className="inline-check"><input type="checkbox" checked={latent} onChange={e=>setLatent(e.target.checked)}/> Synthetic latent reconstruction</label>
        </div>
        <details className="analysis-advanced"><summary>Processing and model settings</summary>
          <div className="analysis-checks">
            {([['detrend','Detrend'],['standardize','Standardize BOLD'],['effective','Estimate regional VAR']] as const)
              .map(([k,t])=><label key={k} className="inline-check"><input type="checkbox" checked={Boolean(advanced[k])}
                onChange={e=>update(k,e.target.checked)}/>{t}</label>)}
          </div>
          <div className="analysis-form">
            {observation?.modality==='EEG'?<>
              {numberField('eegHigh','EEG high-pass Hz',.01)}{numberField('eegLow','EEG low-pass Hz',.01)}
              {numberField('notch','Notch Hz, optional',.01)}{numberField('resample','Resample Hz, optional',.01)}
              <Select name="EEG reference" value={advanced.reference} change={v=>update('reference',v)} options={options(['source','average'])}/>
            </>:<>{numberField('boldHigh','BOLD high-pass Hz, optional',.0001)}
              {numberField('boldLow','BOLD low-pass Hz, optional',.0001)}</>}
            {numberField('seed','Bootstrap seed',0,'1')}{numberField('block','Bootstrap block size',2,'1')}
            {numberField('lag','Maximum VAR lag',1,'1')}{numberField('ridge','VAR ridge penalty',.0001)}
            {numberField('transition','Assumed state transition',0)}{numberField('processVariance','Process variance',.00001)}
            {numberField('measurementVariance','Measurement variance',.00001)}
          </div>
        </details>
        <button className="primary" disabled={!obs||busy}>{busy?'Computing analysis…':'Run scientific analysis'}</button>
      </form>
      {error&&<div className="state error">{error}</div>}
    </Panel>
    <Panel title="Analysis registry">
      {list.error&&<Note>{list.error}</Note>}
      <Select name="Persisted analysis run" value={selected} change={setSelected} options={[
        {value:'',label:'Select a run'},...(list.data||[]).map(r=>({value:r.analysis_run_id,
          label:[r.analysis_run_id,r.modality,r.participant_id,r.status].join(' · ')}))]}/>
      {!list.data?.length&&<Note>No analysis runs yet. Select an observation and launch an analysis.</Note>}
    </Panel>
    {selected&&<><div className="tabs env-tabs">{tabs.map(t=><button key={t} className={tab===t?'chosen':''} onClick={()=>setTab(t)}>{t}</button>)}</div>
      {detail.error?<Note>{detail.error}</Note>:detail.data?<RunView key={selected} run={detail.data} tab={tab} runs={list.data||[]}/>:<Note>Loading analysis…</Note>}</>}
  </>
}

function RunView({run:r,tab,runs}:{run:Run;tab:string;runs:Run[]}) {
  const [node,setNode]=useState(r.node_ids[0]||''),[edge,setEdge]=useState<[number,number]>([0,1])
  const nodeSelect=<Select name={r.modality==='EEG'?'Channel':'Region'} value={node} change={setNode} options={options(r.node_ids)}/>
  if(r.status==='FAILED')return <Note>Analysis failed. {r.error}</Note>
  if(!r.status.startsWith('COMPLETED'))return <Note>{r.status}</Note>
  if(tab==='Overview')return <>
    <Panel title="Analysis record"><div className="detail-list">
      {[['Run',r.analysis_run_id],['Observation',r.input_observation_ids.join(', ')],['Participant',r.participant_id],
        ['Session',r.session_id||'Unavailable'],['Modality',r.modality],['Origin',r.simulated?'Synthetic observation':'Real observation'],
        ['Task',r.task||'Unspecified'],['Status',r.status],['Method version',r.method_version],['Created',r.created_at]]
        .map(([k,v])=><div key={k}><span>{k}</span><strong>{v}</strong></div>)}</div>
    </Panel>
    <Panel title="Processing and provenance"><Json value={{configuration:r.configuration,processing:r.processing,
      atlas:r.atlas_id,atlas_version:r.atlas_version,software:r.software,artifacts:r.artifacts}}/></Panel>
  </>
  if(tab==='Signals')return <Signals run={r} node={node} select={nodeSelect}/>
  if(tab==='Quality')return <Panel title="Quality by region or channel">
    <QualityRibbon run={r}/>
    <div className="table-wrap"><table><thead><tr><th>Node</th><th>Coverage</th><th>SD</th><th>Flat</th><th>High amplitude</th></tr></thead>
      <tbody>{r.quality.nodes.map(n=><tr key={n.id}><td><button className="text-btn" onClick={()=>setNode(n.id)}>{n.id}</button></td>
        <td><div className="coverage-track"><i style={{width:n.coverage*100+'%'}}/></div>{(n.coverage*100).toFixed(1)}%</td>
        <td>{fmt(n.sd)}</td><td>{n.flat?'Yes':'No'}</td><td>{n.high_amplitude_samples??'Unavailable'}</td></tr>)}</tbody></table></div>
    <h3>Selected node · {node}</h3><Json value={r.quality.nodes.find(n=>n.id===node)}/>
    <h3>Definitions and source quality</h3><Json value={{definitions:r.quality.definitions,
      source:r.quality.source_quality,spatial_review:r.quality.spatial_review,missingness:r.quality.missingness}}/>
  </Panel>
  if(tab==='States')return <States run={r} node={node} select={nodeSelect}/>
  if(tab==='Functional'||tab==='Effective')return <ConnectivityView key={tab} run={r} directed={tab==='Effective'} edge={edge} setEdge={setEdge}/>
  if(tab==='Structural')return <Panel title="Structural connectivity"><div className="notice"><strong>Unavailable for real recordings</strong>
    <span>{String(r.structural.reason)}</span></div><Json value={r.structural}/>
    <p>For synthetic anatomy, open Neural World or Environment → Connectivity to inspect simulator ground truth separately.</p></Panel>
  if(tab==='Uncertainty')return <Panel title="Uncertainty by source"><Json value={r.uncertainty}/>
    <h3>Model diagnostics</h3><Json value={{effective:r.effective,latent:r.latent,functional:r.functional}}/>
    <p>Select an edge in Functional or Effective to inspect its bootstrap interval and support.</p></Panel>
  return <Longitudinal run={r} runs={runs}/>
}

function QualityRibbon({run:r}:{run:Run}) {
  const [start,setStart]=useState(0)
  const {data,error}=useGet<Timeline>(base+r.analysis_run_id+'/quality/timeline?start='+start)
  if(!data?.valid_fraction)return <><label>Start sample<input type="number" min="0" value={start}
    onChange={e=>setStart(Math.max(0,+e.target.value))}/></label><Note>{error||'Loading quality timeline…'}</Note></>
  const step=Math.max(1,Math.ceil(data.valid_fraction.length/200))
  const bins=Array.from({length:Math.ceil(data.valid_fraction.length/step)},(_,i)=>{
    const values=data.valid_fraction.slice(i*step,(i+1)*step)
    return values.reduce((a,b)=>a+b,0)/values.length
  })
  return <><label>Start sample<input type="number" min="0" value={start} onChange={e=>setStart(Math.max(0,+e.target.value))}/></label>
    <h3>Timepoint coverage</h3><svg viewBox="0 0 600 36" className="signal-plot" role="img" aria-label="Timepoint coverage ribbon">
    {bins.map((v,i)=><rect key={i} x={600*i/bins.length} y="3" width={600/bins.length+.3} height="22"
      fill={v===0?'#b16a35':'#367d79'} opacity={v===0?1:.2+.8*v}><title>Sample {i*step} · {(v*100).toFixed(1)}% coverage</title></rect>)}
    </svg><p className="chart-note">Original sample indices · {start}–{start+data.valid_fraction.length-1} · amber indicates no valid nodes.</p>
    {data.framewise_displacement_mm&&<><h3>Framewise displacement</h3><Plot time={data.sample_index} unit="sample"
      series={[{name:'Power-style displacement · mm',values:data.framewise_displacement_mm}]}/></>}
    <details><summary>Timepoint annotations</summary><Json value={{sample_index:data.sample_index.slice(0,30),
      source_status:data.source_status?.slice(0,30),source_dvars:data.source_dvars?.slice(0,30)}}/></details></>
}

function Plot({time,series,unit,events=[]}:{time:number[];series:{name:string;values:(number|null)[]}[];
  unit:string;events?:{onset:number;duration:number;trial_type:string}[]}) {
  const colors=['#247277','#b16a35','#657da5','#895e83']
  const values=series.flatMap(s=>s.values.filter((v):v is number=>v!==null&&Number.isFinite(v)))
  if(!time.length||!values.length)return <Note>No valid samples in this window.</Note>
  const lo=Math.min(...values),hi=Math.max(...values),span=hi-lo||1
  const first=time[0],last=time[time.length-1],x=(t:number)=>65+630*(t-first)/(last-first||1)
  const y=(v:number)=>215-180*(v-lo)/span
  return <><svg className="signal-plot" viewBox="0 0 730 255" role="img" aria-label="Signal trajectories">
    {[0,1,2,3,4].map(i=><g key={i}><line x1="65" x2="695" y1={35+i*45} y2={35+i*45} stroke="#d7e1da"/>
      <text x="60" y={39+i*45} textAnchor="end" fontSize="10">{fmt(hi-i*span/4)}</text></g>)}
    {events.filter(e=>e.onset<=last&&e.onset+e.duration>=first).map((e,i)=><rect key={i}
      x={x(Math.max(first,e.onset))} width={Math.max(1,x(Math.min(last,e.onset+e.duration))-x(Math.max(first,e.onset)))}
      y="30" height="185" fill="#b77a39" opacity=".13"><title>{e.trial_type}</title></rect>)}
    {series.map((s,j)=>{
      let d='',joined=false
      s.values.forEach((v,i)=>{if(v===null||!Number.isFinite(v)){joined=false;return}
        d+=(joined?' L':' M')+x(time[i])+' '+y(v);joined=true})
      return <path key={s.name} d={d} fill="none" stroke={colors[j%colors.length]} strokeWidth="1.5"/>
    })}
    <text x="65" y="245" fontSize="11">{fmt(first)} {unit}</text><text x="695" y="245" textAnchor="end" fontSize="11">{fmt(last)} {unit}</text>
  </svg><div className="legend">{series.map((s,i)=><span key={s.name}><i style={{background:colors[i%colors.length]}}/> {s.name}</span>)}
    {!!events.length&&<span>Shaded · task events</span>}</div></>
}

function Signals({run:r,node,select}:{run:Run;node:string;select:ReactNode}) {
  const [start,setStart]=useState(0)
  const query='?columns='+encodeURIComponent(node)+(start?'&start='+start:'')
  const raw=useGet<SignalData>(base+r.analysis_run_id+'/signals?kind=raw'+query.replace('?','&'))
  const processed=useGet<SignalData>(base+r.analysis_run_id+'/signals?kind=processed'+query.replace('?','&'))
  const task=useGet<SignalData>(r.modality==='fMRI'?base+r.analysis_run_id+'/signals?kind=task_fit'+query.replace('?','&'):null)
  const psd=useGet<Spectrum>(r.modality==='EEG'&&r.time_unit==='s'?base+r.analysis_run_id+'/spectrum?region='+encodeURIComponent(node):null)
  const time=processed.data?.time||[]
  const series=[['Original',raw.data],['Processed',processed.data],['Task fit',task.data]] as const
  return <><Panel title="Signal processing workbench"><div className="filters">{select}
    <label>Start sample<input type="number" min="0" step="1" value={start} onChange={e=>setStart(Math.max(0,+e.target.value))}/></label></div>
    {processed.error?<Note>{processed.error}</Note>:processed.data?<Plot time={time} unit={r.time_unit}
      events={r.task_events} series={series.filter(([,d])=>d!==null).map(([name,d])=>({name,values:d!.values.map(v=>v[0])}))}/>:<Note>Loading signal…</Note>}
    <Json value={r.processing}/>
  </Panel>
  {r.modality==='EEG'&&<Panel title="Frequency characteristics">{psd.data?.frequency_hz&&psd.data.power_v2_per_hz?
    <Plot time={psd.data.frequency_hz} unit="Hz" series={[{name:'Welch PSD · V²/Hz',values:psd.data.power_v2_per_hz}]}/>:
    <Note>{psd.data?.reason||'Frequency analysis requires calibrated sampling in seconds.'}</Note>}</Panel>}</>
}

function States({run:r,node,select}:{run:Run;node:string;select:ReactNode}) {
  const {data,error}=useGet<Latent>(base+r.analysis_run_id+'/latent-states?region='+encodeURIComponent(node))
  return <Panel title="Latent state reconstruction">{data?.state&&data.time&&data.variance?
    <><div className="filters">{select}</div><Plot time={data.time} unit={r.time_unit} series={[
      {name:'Smoothed state',values:data.state},
      {name:'Conditional upper 95%',values:data.state.map((v,i)=>v===null?null:v+1.96*Math.sqrt(Math.max(0,data.variance![i])))},
      {name:'Conditional lower 95%',values:data.state.map((v,i)=>v===null?null:v-1.96*Math.sqrt(Math.max(0,data.variance![i])))},
    ]}/><h3>Reconstruction residual</h3><Plot time={data.time} unit={r.time_unit} series={[{name:'Residual',values:data.residual||[]}]}/></>:
    <Note>{error||String(r.latent.reason||'Reconstruction unavailable.')}</Note>}
    <Json value={r.latent}/></Panel>
}

function ConnectivityView({run:r,directed,edge,setEdge}:{run:Run;directed:boolean;edge:[number,number];setEdge:(v:[number,number])=>void}) {
  const [window,setWindow]=useState(0),[threshold,setThreshold]=useState(.15)
  const path=base+r.analysis_run_id+'/connectivity/'+(directed?'effective':'functional')
  const {data,error}=useGet<MatrixData>(path+'?window='+window)
  const [i,j]=edge
  const w=data?.weights, n=r.node_ids.length
  const point=(k:number)=>[220+150*Math.cos(2*Math.PI*k/n-Math.PI/2),190+150*Math.sin(2*Math.PI*k/n-Math.PI/2)]
  const links=w?.flatMap((row,a)=>row.map((v,b)=>v===null||a===b||(!directed&&b<a)||Math.abs(v)<threshold?null:{a,b,v})).filter((v):v is {a:number;b:number;v:number}=>v!==null)
    .sort((a,b)=>Math.abs(b.v)-Math.abs(a.v)).slice(0,120)||[]
  if(error)return <Note>{error}</Note>
  if(!w)return <Panel title={directed?'Directed predictive relationships':'Functional connectivity'}><Note>{String(data?.model?.reason||'Estimate unavailable or loading.')}</Note>
    {data?.model&&<Json value={data.model}/>}</Panel>
  return <><Panel title={directed?'Directed predictive relationships':'Functional connectivity'}>
    <div className="filters">{!directed&&<Select name="Time window" value={String(window)} change={v=>setWindow(+v)}
      options={r.windows.map(x=>({value:String(x.index),label:'Samples '+x.start+'–'+(x.stop-1)}))}/>}
      <label>Network edge threshold<input type="number" min="0" step=".05" value={threshold} onChange={e=>setThreshold(Math.max(0,+e.target.value))}/></label></div>
    <div className="two-col"><div><h3>Weight matrix</h3><div className="analysis-matrix" style={{gridTemplateColumns:'repeat('+n+', 1fr)'}}>
      {w.flatMap((row,a)=>row.map((v,b)=><button key={a+'-'+b} title={r.node_ids[b]+' → '+r.node_ids[a]+' · '+fmt(v)}
        aria-label={r.node_ids[b]+' to '+r.node_ids[a]+': '+fmt(v)} onClick={()=>setEdge([a,b])}
        style={{background:v===null?'#dce1dc':v>=0?'rgba(36,113,116,'+(.12+.88*Math.min(1,Math.abs(v)))+')':'rgba(177,106,53,'+(.12+.88*Math.min(1,Math.abs(v)))+')',
          outline:i===a&&j===b?'2px solid #172f31':undefined}}/>))}</div>
      <p className="chart-note">{directed?'Rows are targets, columns are sources.':'Symmetric weights · Gray cells are unavailable.'}</p>
    </div><div><h3>Network</h3><svg className="network-svg" viewBox="0 0 440 380" role="img" aria-label="Connectivity network">
      <defs><marker id="analysis-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto">
        <path d="M0 0 L10 5 L0 10 Z" fill="#536e69"/></marker></defs>
      {links.map(({a,b,v})=>{const [x,y]=point(directed?b:a),[xx,yy]=point(directed?a:b),d=Math.hypot(xx-x,yy-y)
        return <line key={a+'-'+b} x1={x} y1={y} x2={xx-10*(xx-x)/d} y2={yy-10*(yy-y)/d}
          stroke={v>=0?'#247174':'#b16a35'} strokeWidth={1+Math.min(2,Math.abs(v)*2)} opacity={i===a&&j===b?1:.6}
          markerEnd={directed?'url(#analysis-arrow)':undefined} onClick={()=>setEdge([a,b])}><title>{r.node_ids[b]} → {r.node_ids[a]} · {fmt(v)}</title></line>})}
      {r.node_ids.map((id,k)=>{const [x,y]=point(k);return <g key={id} role="button" tabIndex={0} aria-label={'Select '+id}
        onClick={()=>setEdge([k,j])} onKeyDown={e=>{if(e.key==='Enter')setEdge([k,j])}}>
        <circle cx={x} cy={y} r={i===k||j===k?8:5} fill={i===k||j===k?'#b16a35':'#276b6d'}/>
        <text x={220+(x-220)*1.12} y={190+(y-190)*1.12+3} fontSize="8" textAnchor="middle">{id.replace('S100-','')}</text></g>})}
    </svg><p className="chart-note">Up to 120 strongest edges above threshold.</p></div></div>
    <div className="detail-list"><div><span>Selected edge</span><strong>{r.node_ids[j]} → {r.node_ids[i]}</strong></div>
      {[['Weight',w[i]?.[j]],['Interval lower',data?.low?.[i]?.[j]],['Interval upper',data?.high?.[i]?.[j]],
        ['Bootstrap SE',data?.se?.[i]?.[j]],['Bootstrap support',data?.support?.[i]?.[j]],['Sample count',data?.counts?.[i]?.[j]]]
        .map(([k,v])=><div key={String(k)}><span>{k}</span><strong>{fmt(v as number|null|undefined)}</strong></div>)}</div>
    <Json value={data?.model}/>
  </Panel></>
}

function Longitudinal({run:r,runs}:{run:Run;runs:Run[]}) {
  const [other,setOther]=useState(''),[kind,setKind]=useState('functional')
  const [result,setResult]=useState<{difference:(number|null)[][];note:string;methods:unknown;bands:unknown}|null>(null),[error,setError]=useState('')
  const events=useGet<{event_id:string;event_type:string;category:string;effective_time:number}[]>(r.simulated&&r.world_id?
    '/worlds/'+r.world_id+'/events?participant_id='+encodeURIComponent(r.participant_id):null)
  const candidates=runs.filter(x=>x.analysis_run_id!==r.analysis_run_id&&x.participant_id===r.participant_id&&
    x.modality===r.modality&&x.status.startsWith('COMPLETED'))
  async function compare() {
    setError('');setResult(null)
    try {setResult(await api<{difference:(number|null)[][];note:string;methods:unknown;bands:unknown}>(
      base+r.analysis_run_id+'/compare',jsonPost({other_run_id:other,kind})))}
    catch(e){setError(String(e))}
  }
  return <Panel title="Longitudinal comparison"><div className="filters">
    <Select name="Comparison run" value={other} change={setOther} options={[{value:'',label:'Select a run'},
      ...candidates.map(x=>({value:x.analysis_run_id,label:[x.session_id,x.analysis_run_id].join(' · ')}))]}/>
    <Select name="Result type" value={kind} change={setKind} options={options(['functional','effective','signals'])}/></div>
    <button className="primary" disabled={!other} onClick={compare}>Compare runs</button>
    {!candidates.length&&<Note>Analyze another session of this participant to compare compatible results.</Note>}
    {error&&<div className="state error">{error}</div>}{result&&<>
      <h3>Difference map · right minus left</h3>
      <div className="analysis-matrix" style={{gridTemplateColumns:'repeat('+result.difference[0]?.length+', 1fr)'}}>
        {result.difference.flatMap((row,i)=>row.map((v,j)=><div key={i+'-'+j} title={i+', '+j+' · '+fmt(v)}
          style={{aspectRatio:'1',background:v===null?'#dce1dc':v>=0?'rgba(36,113,116,'+Math.min(1,.15+Math.abs(v))+')':
            'rgba(177,106,53,'+Math.min(1,.15+Math.abs(v))+')'}}/>))}</div>
      <p className="chart-note">{result.note}</p><Json value={{methods:result.methods,bands:result.bands}}/></>}
    {r.simulated&&<><h3>Biological and acquisition events</h3><div className="event-rail">
      {events.data?.map(e=><div key={e.event_id}><small>Tick {e.effective_time} · {e.category}</small> {label(e.event_type)}</div>)}
      {!events.data?.length&&<Note>No events available for this participant.</Note>}</div></>}
    <p>Differences preserve missing values and require compatible methods and sample grids.</p>
  </Panel>
}
