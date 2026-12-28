import { JSDOM } from 'jsdom'
import { spawn } from 'node:child_process'
import { createServer } from 'node:net'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { resolve, join, sep } from 'node:path'
import assert from 'node:assert/strict'

const delay = ms => new Promise(r => setTimeout(r, ms))
const server = createServer()
await new Promise(r => server.listen(0, '127.0.0.1', r))
const port = server.address().port
await new Promise(r => server.close(r))
const temp = await mkdtemp(join(tmpdir(), 'neural-ui-'))
const base = 'http://127.0.0.1:' + port
const child = spawn(process.env.PYTHON_BIN || 'python', ['-m','uvicorn','app.main:app','--host','127.0.0.1','--port',String(port)], {
  cwd: resolve('../backend'), windowsHide: true,
  env: { ...process.env, NEURAL_DATA_DIR: process.env.NEURAL_SMOKE_DATA_DIR || temp, NEURAL_SEED_DEMO: '1' },
  stdio: ['ignore','pipe','pipe']
})
let logs = ''
child.stdout.on('data', d => { logs += d })
child.stderr.on('data', d => { logs += d })
let dom
async function waitFor(check, label) {
  for (let i=0;i<1200;i++) {
    try { if (await check()) return } catch { /* Wait for the local server or render. */ }
    await delay(100)
  }
  throw new Error('Timed out: '+label+'\\n'+logs)
}
try {
  await waitFor(async () => (await fetch(base+'/api/health')).ok, 'API startup')
  const html = await readFile('dist/index.html','utf8')
  const asset = html.match(/src="([^"]+\.js)"/)?.[1]
  assert.ok(asset, 'built JavaScript asset')
  const script = await readFile(join('dist',asset.startsWith('/') ? asset.slice(1) : asset),'utf8')
  dom = new JSDOM('<!doctype html><div id="root"></div>', { url:base, runScripts:'outside-only', pretendToBeVisual:true })
  dom.window.scrollTo = () => {}
  let painted = 0
  dom.window.HTMLCanvasElement.prototype.getContext = () => ({
    fillRect: () => { painted++ }, clearRect: () => {}, fillStyle: ''
  })
  dom.window.fetch = (path, options) => fetch(new URL(path,base), options)
  dom.window.eval(script)
  const text = () => dom.window.document.body.textContent || ''
  const click = label => {
    const button = [...dom.window.document.querySelectorAll('button')].find(b=>b.textContent.trim().endsWith(label))
    assert.ok(button, 'button '+label)
    button.click()
  }
  await waitFor(()=>text().includes('ds002422') && text().includes('w-'), 'overview with live data')
  click('Data Sources')
  await waitFor(()=>text().includes('Panikratova'), 'dataset detail')
  click('Participants')
  await waitFor(()=>text().includes('Participant coverage') && text().includes('SYNTHETIC'), 'participants')
  click('Brain Atlas')
  await waitFor(()=>text().includes('7Networks_LH_Vis_1'), 'atlas')
  click('Neural World')
  await waitFor(()=>text().includes('Simulator ground truth') && dom.window.document.querySelector('svg.network-svg'), 'world graph')
  click('Effective')
  await waitFor(()=>dom.window.document.querySelector('svg[aria-label="Directed effective connectivity"]'), 'effective graph')
  click('Matrix')
  await waitFor(()=>dom.window.document.querySelector('.adj-grid button'), 'matrix')
  click('Activity')
  await waitFor(()=>dom.window.document.querySelector('canvas.heatmap') && painted > 0, 'activity heatmap')
  click('Environment')
  await waitFor(()=>text().includes('Longitudinal Environment Lab'), 'longitudinal laboratory')
  click('Create or retrieve scenario →')
  await waitFor(()=>text().includes('Environment overview'), 'created longitudinal world')
  click('Timeline')
  await waitFor(()=>text().includes('Participant × session timeline'), 'session timeline')
  click('Verify replay')
  await waitFor(()=>text().includes('Replay matched the stored snapshot'), 'deterministic replay')
  click('Interventions')
  await waitFor(()=>text().includes('Intervention and negative-control laboratory') &&
    [...dom.window.document.querySelectorAll('label')].some(l=>l.textContent.includes('Onset tick') &&
      Number(l.querySelector('input')?.value)>0) &&
    [...dom.window.document.querySelectorAll('button')].some(b=>b.textContent.includes('Run matched comparison and schedule')&&!b.disabled),
    'intervention lab ready')
  click('Run matched comparison and schedule')
  await waitFor(()=>text().includes('Stored comparisons') &&
    dom.window.document.querySelector('svg[aria-label="Matched simulated signal trajectories"]'), 'matched comparison')
  click('Scientific Analysis')
  await waitFor(()=>text().includes('Launch an analysis') &&
    dom.window.document.querySelector('select option[value^="sim-"]'), 'analysis observations')
  const source=[...dom.window.document.querySelectorAll('select')].find(s=>s.querySelector('option[value^="sim-"]'))
  const option=[...source.options].find(o=>o.value.startsWith('sim-') && o.textContent.includes('fMRI'))
  assert.ok(option,'synthetic fMRI observation')
  source.value=option.value
  source.dispatchEvent(new dom.window.Event('change',{bubbles:true}))
  await waitFor(()=>!([...dom.window.document.querySelectorAll('button')].find(b=>b.textContent.includes('Run scientific analysis'))?.disabled),
    'analysis source selection')
  click('Run scientific analysis')
  await waitFor(()=>text().includes('Analysis record') && text().includes('COMPLETED'), 'persisted analysis')
  click('Signals')
  await waitFor(()=>dom.window.document.querySelector('svg[aria-label="Signal trajectories"]'), 'processed signals')
  click('Quality')
  await waitFor(()=>dom.window.document.querySelector('svg[aria-label="Timepoint coverage ribbon"]'), 'quality ribbon')
  click('States')
  await waitFor(()=>text().includes('Conditional upper 95%'), 'conditional latent uncertainty')
  click('Functional')
  await waitFor(()=>dom.window.document.querySelector('.analysis-matrix button') &&
    dom.window.document.querySelector('svg[aria-label="Connectivity network"]'), 'functional matrix and network')
  const cell=dom.window.document.querySelector('.analysis-matrix button')
  cell.click()
  await waitFor(()=>text().includes('Bootstrap SE'), 'edge uncertainty')
  click('Effective')
  await waitFor(()=>text().includes('Directed predictive relationships') &&
    dom.window.document.querySelector('.analysis-matrix button'), 'directed analysis')
  if (process.env.NEURAL_SMOKE_DATA_DIR) {
    click('Observations')
    await waitFor(()=>text().includes('Real Observations Lab') && dom.window.document.querySelector('svg.signal-plot'),
      'real BOLD signal')
    const input=dom.window.document.querySelector('input[type="number"]')
    assert.ok(input, 'time window control')
    const setter=Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype,'value').set
    setter.call(input,'10')
    input.dispatchEvent(new dom.window.Event('input',{bubbles:true}))
    input.dispatchEvent(new dom.window.Event('change',{bubbles:true}))
    await waitFor(()=>text().includes('21.00 s'), 'updated time window')
    click('Heatmap')
    await waitFor(()=>dom.window.document.querySelector('canvas.heatmap')?.height===20, 'real parcel heatmap')
    click('Quality')
    await waitFor(()=>text().includes('Represented parcels 18 / 20'), 'real quality coverage')
    click('Provenance')
    await waitFor(()=>text().includes('atlas_sha256') && text().includes('sub-01_task-arithm_run-01_bold.nii.gz'),
      'source and processing provenance')
  }
  click('Scientific Evidence')
  await waitFor(()=>text().includes('Object catalogue') && dom.window.document.querySelector('svg.eg-graph') &&
    dom.window.document.querySelector('.eg-scroll .list-item'),
    'persistent evidence graph')
  click('Run synthetic evidence demonstration')
  await waitFor(()=>text().includes('Hypothesis registry') && text().includes('Demo · method sensitivity'),
    'synthetic evidence lifecycle')
  click('Contradictions')
  await waitFor(()=>text().includes('Contradictory relationships') && text().includes('Method-specific estimate'),
    'recorded contradictions')
  click('Claims')
  await waitFor(()=>text().includes('Claim registry') && text().includes('Demo · estimator comparison'), 'claim history')
  click('Impact')
  await waitFor(()=>text().includes('Reassessment queue') && text().includes('Demonstrate upstream metadata review'),
    'persisted reassessment queue')
  click('Audit')
  await waitFor(()=>text().includes('Scientific audit history') && text().includes('INVALIDATION_EXECUTED'),
    'persistent audit history')
  const created=await fetch(base+'/api/worlds/longitudinal',{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({
      config:{seed:781,participants:1,sessions:2,regions:4,time_steps:80},demo_schedule:false,initial_sessions:2})})
  assert.ok(created.ok,'longitudinal observation fixture')
  click('Investigator')
  await waitFor(()=>text().includes('Agent registry') && text().includes('Synthetic longitudinal'),'investigator overview')
  click('New investigation')
  await waitFor(()=>text().includes('Configure research objective') && text().includes('Permitted modalities'),'objective form')
  const invTab = label => {
    const button=[...dom.window.document.querySelectorAll('.inv-tabs button')].find(b=>b.textContent.trim()===label)
    assert.ok(button,'investigator tab '+label)
    button.click()
  }
  invTab('Overview')
  await waitFor(()=>dom.window.document.querySelector('.inv-scenarios article button:not([disabled])'),'scenario controls')
  const scenario=[...dom.window.document.querySelectorAll('.inv-scenarios article')]
    .find(a=>a.textContent.includes('Synthetic longitudinal'))
  assert.ok(scenario,'longitudinal scenario')
  scenario.querySelector('button').click()
  await waitFor(()=>text().includes('Research timeline') && text().includes('COMPLETED'),'investigation completed')
  invTab('Plan')
  await waitFor(()=>dom.window.document.querySelector('.inv-node'),'dependency graph')
  dom.window.document.querySelector('.inv-node').click()
  await waitFor(()=>text().includes('Task inspector') && text().includes('dependencies'),'task details')
  invTab('Tools')
  await waitFor(()=>text().includes('list_datasets'),'recorded tool calls')
  invTab('Memory')
  await waitFor(()=>text().includes('Cross-investigation memory'),'scoped memory')
  invTab('Report')
  await waitFor(()=>text().includes('Scientific findings') && text().includes('Export Markdown'),'research report')
  await waitFor(()=>text().includes('Longitudinal comparisons') && text().includes('no change significance test'),
    'longitudinal comparison report')
  console.log('Dashboard DOM smoke test passed against the live API.')
} finally {
  dom?.window.close()
  child.kill()
  if (resolve(temp).startsWith(resolve(tmpdir())+sep+'neural-ui-')) {
    await delay(500)
    await rm(temp,{recursive:true,force:true,maxRetries:5,retryDelay:300})
  }
}

