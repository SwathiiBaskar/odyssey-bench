import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from './types'

type Acquisition = {
  acquisition_id: string; dataset_id: string; participant_id: string; session_id: string
  modality: string; task: string | null; run: string | null
}
type Artifact = Acquisition & {
  observation_id: string; region_ids: string[]; channel_ids: string[]; data_shape: number[]
  data_units: string; repetition_time: number | null; sampling_frequency: number | null
  preprocessing_status: string; processing_configuration: Record<string,unknown>
  quality_metrics: Record<string,unknown>; uncertainty_descriptors: Record<string,unknown>
  provenance: Record<string,unknown>; source_files: {relative_path:string;sha256:string}[]
}
type WindowData = { time:number[]; indices:number[]; values:(number|null)[][]; valid:boolean[][]; frame_status:string[]; column_ids:string[]; units:string }
type Job = { job_id:string; status:string; result?:{observation_id?:string}; error?:string }
type Quality = { valid_frames?:number; volume_count?:number; valid_regions?:number; total_regions?:number;
  fd_available?:boolean; mean_fd?:number|null; spatial_review?:string;
  fd_trace?:(number|null)[]; channel_count?:number; bad_channel_count?:number;
  regions?:{region_id:string;voxels:number;valid_frames:number;tsnr:number|null}[] }
const colors=['#23676a','#a6602a','#617ca1','#856a91','#51845c','#a04d53']

type Validation = { observation_id:string; report:{qc_id:string;status:string;child_observation_id:string|null;
  spatial?:{status:string;coverage:{region_id:string;aligned_voxels:number;cause:string}[]};
  mean_fd_mm?:number;mean_dvars?:number;distortion?:string;eeg?:{channel_count:number}} }

function ValidationPanel({id,onComplete}:{id:string;onComplete:()=>void}) {
  const [reports,setReports]=useState<Validation[]>([]),[job,setJob]=useState<Job|null>(null)
  const [error,setError]=useState('')
  useEffect(()=>{
    let live=true
    api<Validation[]>('/observations/'+id+'/validation').then(v=>{if(live)setReports(v)})
      .catch(e=>{if(live)setError(String(e))})
    return ()=>{live=false}
  },[id,job?.status])
  useEffect(()=>{
    if(!job||!['queued','running'].includes(job.status))return
    const timer=setTimeout(()=>api<Job>('/jobs/'+job.job_id).then(j=>{
      setJob(j)
      if(j.status==='complete')onComplete()
      if(j.status==='failed'||j.status==='interrupted')setError(j.error||j.status)
    }).catch(e=>setError(String(e))),1500)
    return ()=>clearTimeout(timer)
  },[job,onComplete])
  async function validate() {
    setError('')
    try {setJob(await api<Job>('/observations/'+id+'/validate',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({motion:true})}))}
    catch(e){setError(String(e))}
  }
  return <><h3>Scientific validation</h3>
    <button disabled={!!job&&['queued','running'].includes(job.status)} onClick={validate}>Run validation</button>
    {job&&<p className="chart-note">Validation job · {job.status}</p>}
    {error&&<div className="state error">{error}</div>}
    {reports.length===0&&<p className="chart-note">No structured validation report for this artifact yet.</p>}
    {reports.map(({report:r})=><div key={r.qc_id}>
      <p><span className="badge">{r.status}</span> {r.qc_id}</p>
      {r.spatial&&<><img className="qc-overlay" src={'/api/quality-reports/'+r.qc_id+'/overlay'}
        alt="Registration overlay for independent visual review"/>
        <p className="chart-note">Mean FD {r.mean_fd_mm?.toFixed(3)} mm · Distortion {r.distortion}</p>
        {r.spatial.coverage.filter(c=>!c.aligned_voxels).map(c=><p className="chart-note" key={c.region_id}>
          {c.region_id} · {c.cause}</p>)}</>}
      {r.child_observation_id&&<p className="chart-note">Derived artifact · {r.child_observation_id}</p>}
    </div>)}
  </>
}

function SignalPlot({data,scale}:{data:WindowData;scale:number}) {
  const [hover,setHover]=useState<number|null>(null)
  const all=data.values.flat().filter((v):v is number=>v!==null).map(v=>v*scale)
  if(!all.length) return <div className="state">No valid samples in this window.</div>
  const lo=Math.min(...all), hi=Math.max(...all), span=hi-lo||1
  const x=(i:number)=>65+((data.time[i]-data.time[0])/(data.time.at(-1)!-data.time[0]||1))*655
  const y=(v:number)=>225-(v*scale-lo)/span*195
  return <><svg className="signal-plot" viewBox="0 0 750 265" role="img" aria-label="Measured signal time series"
    onMouseLeave={()=>setHover(null)} onMouseMove={e=>{
      const r=e.currentTarget.getBoundingClientRect()
      const px=(e.clientX-r.left)/r.width*750
      let best=0
      for(let i=1;i<data.time.length;i++) if(Math.abs(x(i)-px)<Math.abs(x(best)-px)) best=i
      setHover(best)
    }}>
    {[0,1,2,3,4].map(i=><g key={i}><line x1="65" x2="720" y1={30+i*48.75} y2={30+i*48.75} stroke="#dce5df"/>
      <text x="58" y={34+i*48.75} textAnchor="end" fontSize="10" fill="#637477">{(hi-i*span/4).toPrecision(4)}</text></g>)}
    {data.frame_status.map((s,i)=>s==='censored'?<rect key={i} x={x(i)-2} y="30" width="4" height="195" fill="#d6a16a" opacity=".55"/>:null)}
    {data.column_ids.map((id,c)=>{
      let path='', connected=false
      data.values.forEach((row,i)=>{
        const v=row[c]
        if(v===null){connected=false;return}
        path+=(connected?' L':' M')+x(i).toFixed(2)+' '+y(v).toFixed(2);connected=true
      })
      return <path key={id} d={path} fill="none" stroke={colors[c%colors.length]} strokeWidth="1.6"/>
    })}
    {hover!==null&&<line x1={x(hover)} x2={x(hover)} y1="30" y2="225" stroke="#637477" strokeDasharray="3 3"/>}
    <text x="65" y="250" fontSize="11" fill="#637477">{data.time[0].toFixed(2)} s</text>
    <text x="720" y="250" fontSize="11" textAnchor="end" fill="#637477">{data.time.at(-1)!.toFixed(2)} s</text>
  </svg>
  <div className="legend">{data.column_ids.map((id,i)=><span key={id}><i style={{background:colors[i%colors.length]}}/> {id}</span>)}</div>
  {hover!==null&&<p className="chart-note">t = {data.time[hover].toFixed(3)} s · {data.values[hover].map(v=>v===null?'missing':(v*scale).toPrecision(5)).join(' / ')}</p>}</>
}

function SignalHeatmap({data,onSelect}:{data:WindowData;onSelect:(id:string)=>void}) {
  const ref=useRef<HTMLCanvasElement>(null)
  useEffect(()=>{
    const ctx=ref.current?.getContext('2d')
    if(!ctx) return
    const vals=data.values.flat().filter((v):v is number=>v!==null)
    const lo=vals.length?Math.min(...vals):0, hi=vals.length?Math.max(...vals):1
    data.values.forEach((row,x)=>row.forEach((v,y)=>{
      const t=v===null?0:(v-lo)/(hi-lo||1)
      ctx.fillStyle=v===null?(data.frame_status[x]==='censored'?'#bd8754':'#cbd2ce'):
        'rgb('+Math.round(242-205*t)+','+Math.round(247-143*t)+','+Math.round(242-137*t)+')'
      ctx.fillRect(x,y,1,1)
    }))
  },[data])
  return <><canvas ref={ref} className="heatmap" width={data.time.length} height={data.column_ids.length}
    aria-label="Measured signals by time" onClick={e=>{
      const r=e.currentTarget.getBoundingClientRect()
      const i=Math.min(data.column_ids.length-1,Math.floor((e.clientY-r.top)/r.height*data.column_ids.length))
      if(i>=0) onSelect(data.column_ids[i])
    }}/><p className="chart-note">Rows follow acquisition column order. Select a row to compare its signal.
      Grey denotes missing data, amber censored frames.</p></>
}

export function ObservationLab({focus=''}:{focus?:string}) {
  const [acqs,setAcqs]=useState<Acquisition[]>([]),[obs,setObs]=useState<Artifact[]>([])
  const [modality,setModality]=useState('fMRI'),[dataset,setDataset]=useState(''),[participant,setParticipant]=useState('')
  const [session,setSession]=useState(''),[task,setTask]=useState(''),[run,setRun]=useState('')
  const [acqId,setAcqId]=useState(''),[obsId,setObsId]=useState(''),[columns,setColumns]=useState<string[]>([])
  const [start,setStart]=useState(0),[length,setLength]=useState(160),[data,setData]=useState<WindowData|null>(null)
  const [tab,setTab]=useState('Signals'),[error,setError]=useState(''),[job,setJob]=useState<Job|null>(null)
  const [revision,setRevision]=useState(0),[quality,setQuality]=useState<Quality|null>(null)
  const [heatmap,setHeatmap]=useState<WindowData|null>(null)
  useEffect(()=>{
    const o=obs.find(x=>x.observation_id===focus)
    if(o) {
      setModality(o.modality);setDataset(o.dataset_id);setParticipant(o.participant_id)
      setSession(o.session_id);setTask(o.task||'');setRun(o.run||'')
      setAcqId(o.acquisition_id);setObsId(o.observation_id)
    }
  },[focus,obs])
  useEffect(()=>{
    let live=true
    Promise.all([api<Acquisition[]>('/acquisitions'),api<Artifact[]>('/observations')])
      .then(([a,o])=>{if(live){setAcqs(a);setObs(o)}}).catch(e=>{if(live)setError(String(e))})
    return ()=>{live=false}
  },[revision])
  useEffect(()=>{
    if(!job || !['queued','running'].includes(job.status)) return
    const timer=setTimeout(()=>api<Job>('/jobs/'+job.job_id).then(j=>{
      setJob(j)
      if(j.status==='complete') {setRevision(v=>v+1);if(j.result?.observation_id) setObsId(j.result.observation_id)}
      if(j.status==='failed'||j.status==='interrupted') setError(j.error||j.status)
    }).catch(e=>setError(String(e))),1500)
    return ()=>clearTimeout(timer)
  },[job])
  const scoped=acqs.filter(a=>a.modality===modality)
  const datasets=[...new Set(scoped.map(a=>a.dataset_id))]
  const d=dataset||datasets[0]||''
  const byD=scoped.filter(a=>a.dataset_id===d)
  const participants=[...new Set(byD.map(a=>a.participant_id))]
  const p=participant||participants[0]||''
  const byP=byD.filter(a=>a.participant_id===p)
  const sessions=[...new Set(byP.map(a=>a.session_id))]
  const s=session||sessions[0]||''
  const byS=byP.filter(a=>a.session_id===s)
  const tasks=[...new Set(byS.map(a=>a.task||''))]
  const t=task||tasks[0]||''
  const byT=byS.filter(a=>(a.task||'')===t)
  const runs=[...new Set(byT.map(a=>a.run||''))]
  const r=run||runs[0]||''
  const available=byT.filter(a=>(a.run||'')===r)
  const acq=available.find(a=>a.acquisition_id===acqId)||available[0]
  const artifacts=obs.filter(o=>o.acquisition_id===acq?.acquisition_id)
  const artifact=artifacts.find(o=>o.observation_id===obsId)||artifacts[0]
  const labels=useMemo(()=>artifact?(modality==='fMRI'?artifact.region_ids:artifact.channel_ids):[],
    [artifact,modality])
  const selected=columns.filter(c=>labels.includes(c))
  const active=selected.length?selected:labels.slice(0,3)
  const n=artifact?.data_shape[0]||0
  const end=Math.min(n,start+length)
  const columnKey=active.join(',')
  useEffect(()=>{
    let live=true
    setData(null);setQuality(null)
    if(artifact) {
      api<WindowData>('/observations/'+artifact.observation_id+'/timeseries?columns='+encodeURIComponent(columnKey)+
        '&start='+start+'&stop='+end).then(v=>{if(live)setData(v)}).catch(e=>{if(live)setError(String(e))})
      api<Quality>('/observations/'+artifact.observation_id+'/quality')
        .then(v=>{if(live)setQuality(v)}).catch(e=>{if(live)setError(String(e))})
    }
    return ()=>{live=false}
  },[artifact,start,end,columnKey])
  useEffect(()=>{
    let live=true
    setHeatmap(null)
    if(artifact && tab==='Heatmap' && labels.length) {
      const cols=labels.slice(0,64).join(',')
      api<WindowData>('/observations/'+artifact.observation_id+'/timeseries?columns='+encodeURIComponent(cols)+
        '&start='+start+'&stop='+end).then(v=>{if(live)setHeatmap(v)}).catch(e=>{if(live)setError(String(e))})
    }
    return ()=>{live=false}
  },[artifact,tab,start,end,labels])
  function reset() {
    setDataset('');setParticipant('');setSession('');setTask('');setRun('');setAcqId('')
    setObsId('');setColumns([]);setStart(0);setError('')
  }
  async function launch(path:string,body:unknown) {
    setError('')
    try {setJob(await api<Job>(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}))}
    catch(e){setError(String(e))}
  }
  function choose(label:string,value:string,options:string[],change:(v:string)=>void) {
    return <label>{label}<select value={value} onChange={e=>change(e.target.value)}>
      {options.map(v=><option key={v} value={v}>{v||'Unspecified'}</option>)}</select></label>
  }
  const busy=job&&['queued','running'].includes(job.status)
  function toggle(id:string) {
    if(active.includes(id)) {if(active.length>1)setColumns(active.filter(x=>x!==id))}
    else if(active.length<6)setColumns([...active,id])
  }
  return <>
    <div className="notice"><strong>Recorded measurements</strong><span>Independent datasets · BOLD regional signals and EEG sensor signals</span></div>
    <div className="filters">
      {choose('Modality',modality,['fMRI','EEG'],v=>{setModality(v);reset()})}
      {choose('Dataset',d,datasets,v=>{reset();setDataset(v)})}
      {choose('Participant',p,participants,v=>{setParticipant(v);setSession('');setTask('');setRun('');setObsId('');setStart(0)})}
      {choose('Session',s,sessions,v=>{setSession(v);setTask('');setRun('');setObsId('');setStart(0)})}
      {choose('Task',t,tasks,v=>{setTask(v);setRun('');setObsId('');setStart(0)})}
      {choose('Run',r,runs,v=>{setRun(v);setObsId('');setStart(0)})}
    </div>
    {error&&<div className="state error">{error}</div>}
    {job&&<div className="state">Job {job.job_id} · {job.status}{job.error?' · '+job.error:''}</div>}
    {!acq&&<div className="panel"><h2>No {modality} acquisitions loaded</h2>
      <p className="chart-note">{modality==='fMRI'?'Download the public demonstration run to begin.':'Import an EDF recording using the observation CLI.'}</p>
      {modality==='fMRI'&&<button className="primary" disabled={!!busy} onClick={()=>launch('/downloads',{})}>Download example BOLD run</button>}</div>}
    {acq&&<div className="panel"><div className="panel-head"><h2>Acquisition</h2><span className="badge">{acq.acquisition_id}</span></div>
      {available.length>1&&choose('Acquisition',acq.acquisition_id,available.map(a=>a.acquisition_id),v=>{setAcqId(v);setObsId('');setStart(0)})}
      <p>{artifact?artifact.preprocessing_status:'Discovered · No processed artifact'}</p>
      <button className="primary" disabled={!!busy} onClick={()=>launch('/acquisitions/'+acq.acquisition_id+'/process',{})}>Process acquisition</button>
      {artifacts.length>1&&choose('Artifact',artifact?.observation_id||'',artifacts.map(o=>o.observation_id),v=>{setObsId(v);setStart(0);setColumns([])})}
    </div>}
    {artifact&&<>
      <div className="panel"><div className="panel-head"><div><div className="eyebrow">OBSERVATION</div><h2>{artifact.observation_id}</h2></div>
        <span className="badge teal">{artifact.data_units}</span></div>
        <div className="filters">
          <label>Start sample<input type="number" min={0} max={Math.max(0,n-1)} value={start}
            onChange={e=>setStart(Math.min(n-1,Math.max(0,+e.target.value)))}/></label>
          <label>Window samples<input type="number" min={1} max={2000} value={length}
            onChange={e=>setLength(Math.min(2000,Math.max(1,+e.target.value)))}/></label>
          <button onClick={()=>setStart(Math.max(0,start-length))}>← Previous</button>
          <button onClick={()=>setStart(Math.min(Math.max(0,n-length),start+length))}>Next →</button>
        </div>
        <div className="signal-select">{labels.map(id=><label key={id}><input type="checkbox" checked={active.includes(id)} onChange={()=>toggle(id)}/>{id}</label>)}</div>
        <div className="tabs">{['Signals','Heatmap','Quality','Provenance'].map(v=><button key={v} className={tab===v?'chosen':''} onClick={()=>setTab(v)}>{v}</button>)}</div>
        {tab==='Signals'&&(data?<SignalPlot data={data} scale={modality==='EEG'?1e6:1}/>:<div className="state">Loading window…</div>)}
        {tab==='Heatmap'&&(heatmap?<><SignalHeatmap data={heatmap} onSelect={toggle}/>
          {heatmap.column_ids.length<labels.length&&<p className="chart-note">Showing the first 64 channels.</p>}</>:
          <div className="state">Loading window…</div>)}
        {tab==='Quality'&&<><h3>Measured quality and coverage</h3>
          <ValidationPanel key={artifact.observation_id} id={artifact.observation_id} onComplete={()=>setRevision(v=>v+1)}/>
          {quality&&modality==='EEG'&&<p className="chart-note">Channels {quality.channel_count??'—'} ·
            {' '}Source bad channels {quality.bad_channel_count??'—'}</p>}
          {quality&&modality==='fMRI'&&<><p className="chart-note">Usable volumes {quality.valid_frames??'—'} / {quality.volume_count??'—'} ·
            {' '}Represented parcels {quality.valid_regions??'—'} / {quality.total_regions??'—'}</p>
            <p className="chart-note">Mean framewise displacement {quality.fd_available?
              quality.mean_fd?.toFixed(3)+' mm':'unavailable'} · Spatial review {quality.spatial_review??'not applicable'}</p>
            {quality.fd_trace&&<svg className="signal-plot" viewBox="0 0 600 100" role="img" aria-label="Framewise displacement in millimetres">
              <polyline fill="none" stroke="#23676a" strokeWidth="2" points={quality.fd_trace.map((v,i)=>
                v===null?'':(i*600/Math.max(1,quality.fd_trace!.length-1))+','+(90-80*v/Math.max(0.001,...quality.fd_trace!.filter((x):x is number=>x!==null)))).filter(Boolean).join(' ')}/>
            </svg>}
            {quality.regions&&<div className="coverage-list">{quality.regions.map(v=><div key={v.region_id}>
              <span>{v.region_id}</span><span className="coverage-track">
                <i style={{width:(v.voxels?Math.min(100,100*v.valid_frames/(quality.volume_count||1)):0)+'%'}}/>
              </span><span>{v.voxels} voxels</span></div>)}</div>}</>}
          <pre className="metadata-view">{JSON.stringify(quality,null,2)}</pre>
          <h3>Uncertainty descriptors</h3><pre className="metadata-view">{JSON.stringify(artifact.uncertainty_descriptors,null,2)}</pre></>}
        {tab==='Provenance'&&<><h3>Source files</h3><pre className="metadata-view">{JSON.stringify(artifact.source_files,null,2)}</pre>
          <h3>Processing configuration</h3><pre className="metadata-view">{JSON.stringify(artifact.processing_configuration,null,2)}</pre>
          <h3>Processing provenance</h3><pre className="metadata-view">{JSON.stringify(artifact.provenance,null,2)}</pre></>}
        <p className="chart-note">{modality==='EEG'?'EEG display scaled from V to µV. Sampling rate '+artifact.sampling_frequency+' Hz.':
          'BOLD source intensity units · TR '+(artifact.repetition_time??'variable')+' s · '+artifact.preprocessing_status}</p>
      </div>
    </>}
  </>
}
