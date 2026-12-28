import { useEffect, useRef, useState } from 'react'
import type { Matrix } from './types'

export function Connectivity({matrix, directed}: {matrix: Matrix; directed: boolean}) {
  const [selected, setSelected] = useState<number | null>(null)
  const n = matrix.region_ids.length
  const point = (i: number) => {
    const a = 2*Math.PI*i/n-Math.PI/2
    return [220+151*Math.cos(a), 190+151*Math.sin(a)]
  }
  return <div>
    <svg className="network-svg" viewBox="0 0 440 380" role="img" aria-label={directed?'Directed effective connectivity':'Structural connectivity'}>
      <defs>{[['positive','#4e918e'],['negative','#bf8350']].map(([id,color])=><marker key={id} id={'arrow-'+id} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0 L10 5 L0 10 Z" fill={color}/></marker>)}</defs>
      {matrix.values.flatMap((row,i)=>row.map((v,j)=>{
        if(i===j || Math.abs(v)<0.001 || (!directed && j<i)) return null
        const [x,y]=point(directed?j:i), [xx,yy]=point(directed?i:j)
        const d=Math.hypot(xx-x,yy-y), ex=xx-(xx-x)*12/d, ey=yy-(yy-y)*12/d
        const active=selected===null || selected===i || selected===j
        return <line key={i+'-'+j} x1={x} y1={y} x2={ex} y2={ey}
          stroke={v>0?'#4e918e':'#bf8350'} strokeWidth={0.6+Math.abs(v)*2}
          opacity={active?0.65:0.08} markerEnd={directed?'url(#arrow-'+(v>0?'positive':'negative')+')':undefined}/>
      }))}
      {matrix.region_ids.map((id,i)=>{
        const [x,y]=point(i)
        const [lx,ly]=[220+(x-220)*1.16,190+(y-190)*1.16]
        return <g key={id} tabIndex={0} role="button" aria-label={'Select '+id}
          onClick={()=>setSelected(selected===i?null:i)} onKeyDown={e=>{if(e.key==='Enter'||e.key===' ') setSelected(selected===i?null:i)}}>
          <circle cx={x} cy={y} r={selected===i?9:6} fill={selected===i?'#c07e3e':'#245e62'} stroke="#fff" strokeWidth="2"/>
          <text x={lx} y={ly+3} textAnchor="middle" fontSize="9" fill="#40545a">{id.replace('S100-','')}</text>
        </g>
      })}
    </svg>
    <p className="chart-note">{selected===null?'Select a node to highlight its connections.':'Selected '+matrix.region_ids[selected]}</p>
  </div>
}

export function Adjacency({matrix}: {matrix: Matrix}) {
  const [cell,setCell]=useState<[number,number] | null>(null)
  const n=matrix.region_ids.length
  return <div><div className="adj-grid" style={{gridTemplateColumns:'repeat('+n+', 1fr)'}}>
    {matrix.values.flatMap((row,i)=>row.map((v,j)=><button key={i+'-'+j}
      title={matrix.region_ids[j]+' → '+matrix.region_ids[i]+': '+v.toFixed(3)}
      aria-label={matrix.region_ids[j]+' to '+matrix.region_ids[i]+': '+v.toFixed(3)}
      style={{background:v>=0?'rgba(34,105,105,'+Math.min(1,Math.abs(v)*1.8)+')':'rgba(180,106,55,'+Math.min(1,Math.abs(v)*3)+')'}}
      onClick={()=>setCell([i,j])}/>))}
  </div><p className="chart-note">{cell?matrix.region_ids[cell[1]]+' → '+matrix.region_ids[cell[0]]+'  '+matrix.values[cell[0]][cell[1]].toFixed(3):'Rows are targets, columns are sources. Select a cell.'}</p></div>
}

export function Heatmap({matrix}: {matrix: Matrix}) {
  const canvas=useRef<HTMLCanvasElement>(null)
  useEffect(()=>{
    const ctx=canvas.current?.getContext('2d')
    if(!ctx) return
    const rows=matrix.values, width=rows[0]?.length||0
    const max=Math.max(0.001,...rows.map(r=>Math.max(...r.map(Math.abs))))
    rows.forEach((r,i)=>r.forEach((v,j)=>{
      const t=Math.min(1,Math.abs(v)/max)
      const base=v>=0?[24,105,108]:[178,105,57]
      const color=base.map(c=>Math.round(247+(c-247)*t))
      ctx.fillStyle='rgb('+color.join(',')+')';ctx.fillRect(j,i,1,1)
    }))
    if(width===0) ctx.clearRect(0,0,1,1)
  },[matrix])
  return <div><canvas ref={canvas} width={matrix.values[0]?.length||1} height={matrix.values.length}
    className="heatmap" aria-label="Simulated latent activity by region and time"/>
    <div className="axis"><span>Time step 1</span><span>{matrix.values[0]?.length}</span></div>
    <p className="chart-note">Rows follow the world region order. Colour is scaled to the maximum absolute activity.</p></div>
}

