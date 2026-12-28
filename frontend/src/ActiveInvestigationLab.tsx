import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from './types'

type Run = { investigation_id: string; objective?: { research_question?: string }; status: string }
type HypothesisSet = { set_id: string; investigation_id: string; records: { kind: string; id?: string; statement?: string }[] }
type World = { world_id: string; clock: number; config: { sessions: number; time_steps: number } }
type Candidate = {
  experiment_candidate_id: string; research_question: string; experiment_type: string; world_id: string
  selected_modality: string; target_regions: string[]; feasibility_status: string; selection_status: string
  estimated_cost: Record<string, number>; risk_assessment: { index: number; factors: string[]; clinical_risk: string }
  expected_information_value: { bayesian_eig: number | null; reason: string; heuristic: { metric: string; value: number; explanation: string } }
  decision_utility: { value: number; discrimination_value: number; experiment_cost: number; risk_index: number }
  predicted_outcomes: { prediction_id: string; hypothesis_id: string; predicted_direction: string; predicted_outcome: { signature: string; description: string }; uncertainty: string }[]
}
type Budget = { allocation: Record<string, number>; spent: Record<string, number>; reserved: Record<string, number>; remaining: Record<string, number> }
type Execution = { experiment_id: string; candidate_id: string; status: string; outcome_id?: string }
type Outcome = { actual?: Record<string, unknown>; comparisons?: { comparison_id: string; matched_random_streams: boolean; observation_ids: Record<string, string>; status: string }[]; provenance?: { world_id: string; observation_ids: string[] } }
type History = { experiment_candidate: Candidate[]; experiment_decision: { selected_experiment_id?: string; selection_reason: string }[]; experiment_execution: Execution[]; actual_outcome: Outcome[]; active_round: { round: number; status: string; candidate_id: string }[] }

export function ActiveInvestigationLab() {
  const [runs, setRuns] = useState<Run[]>([]), [sets, setSets] = useState<HypothesisSet[]>([]), [worlds, setWorlds] = useState<World[]>([])
  const [rid, setRid] = useState(''), [sid, setSid] = useState(''), [wid, setWid] = useState('')
  const [candidates, setCandidates] = useState<Candidate[]>([]), [decision, setDecision] = useState<History['experiment_decision'][number] | null>(null)
  const [budget, setBudget] = useState<Budget | null>(null), [history, setHistory] = useState<History | null>(null)
  const [stopping, setStopping] = useState<{ status: string; reason: string } | null>(null)
  const [selected, setSelected] = useState(''), [typeFilter, setTypeFilter] = useState('ALL'), [feasFilter, setFeasFilter] = useState('ALL')
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [message, setMessage] = useState('')
  useEffect(() => {
    Promise.all([api<Run[]>('/investigations'), api<HypothesisSet[]>('/reasoning/hypothesis-sets'), api<World[]>('/longitudinal/worlds')])
      .then(([r, h, w]) => { setRuns(r); setSets(h); setWorlds(w); const run = r.find(x => h.some(s => s.investigation_id === x.investigation_id)); if (run) { setRid(run.investigation_id); const hs = h.find(s => s.investigation_id === run.investigation_id); if (hs) setSid(hs.set_id) } if (w[0]) setWid(w[0].world_id) })
      .catch(e => setError(String(e)))
  }, [])
  const availableSets = useMemo(() => sets.filter(x => x.investigation_id === rid), [sets, rid])
  const filtered = candidates.filter(c => (typeFilter === 'ALL' || c.experiment_type === typeFilter) && (feasFilter === 'ALL' || c.feasibility_status === feasFilter))
  const focus = candidates.find(c => c.experiment_candidate_id === selected) || filtered[0]

  const refresh = useCallback(async () => {
    const [c, b, h, d, s] = await Promise.all([api<Candidate[]>(`/investigations/${rid}/experiments/candidates`), api<Budget>(`/investigations/${rid}/budget`).catch(() => null), api<History>(`/investigations/${rid}/experiment-history`), api<History['experiment_decision']>(`/investigations/${rid}/experiments/decisions`), api<{ status: string; reason: string }>(`/investigations/${rid}/stopping-decision`).catch(() => null)])
    setCandidates(c); setBudget(b); setHistory(h); setDecision(d.at(-1) || null); setStopping(s); if (!selected && c[0]) setSelected(c[0].experiment_candidate_id)
  }, [rid, selected])
  useEffect(() => { if (rid) void refresh().catch(e => setError(String(e))) }, [rid, refresh])
  async function action(label: string, fn: () => Promise<unknown>) {
    setBusy(true); setError(''); setMessage('')
    try { await fn(); await refresh(); setMessage(label) } catch (e) { setError(String(e)) } finally { setBusy(false) }
  }
  const post = (path: string, body: unknown) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const executeCandidate = focus && decision?.selected_experiment_id === focus.experiment_candidate_id
  return <div className="active-lab">
    <div className="active-toolbar">
      <label>Investigation<select value={rid} onChange={e => { setRid(e.target.value); const h = sets.find(x => x.investigation_id === e.target.value); setSid(h?.set_id || ''); setCandidates([]) }}><option value="">Choose an investigation</option>{runs.map(r => <option key={r.investigation_id} value={r.investigation_id}>{r.investigation_id} · {r.status}</option>)}</select></label>
      <label>Hypothesis set<select value={sid} onChange={e => setSid(e.target.value)}>{availableSets.map(s => <option key={s.set_id} value={s.set_id}>{s.set_id}</option>)}</select></label>
      <label>Synthetic world<select value={wid} onChange={e => setWid(e.target.value)}>{worlds.map(w => <option key={w.world_id} value={w.world_id}>{w.world_id} · tick {w.clock}</option>)}</select></label>
      <button className="primary" disabled={busy || !rid || !sid || !wid} onClick={() => void action('Candidates generated from the selected hypothesis set', () => post(`/investigations/${rid}/experiments/candidates`, { hypothesis_set_id: sid, world_id: wid, budget: { experiment: 30, acquisition: 20, processing: 20, storage: 20, tools: 20, maximum_experiments: 3, minimum_discrimination: 0.05 }, include_intervention: true, include_acquisition: true }))}>Generate candidates</button>
    </div>
    {error && <div className="state error">{error}</div>}{message && <div className="state">{message}</div>}
    <div className="metrics active-metrics"><div><small>Hypothesis set</small><strong>{sid ? sid.slice(0, 14) : '—'}</strong><span>Current reasoning record</span></div><div><small>Candidates</small><strong>{candidates.length}</strong><span>{candidates.filter(x => x.feasibility_status === 'FEASIBLE').length} feasible</span></div><div><small>Completed rounds</small><strong>{history?.active_round.length ?? 0}</strong><span>{decision?.selected_experiment_id ? 'Next action selected' : 'Review stopping decision'}</span></div><div><small>Information method</small><strong>Discrimination</strong><span>Bayesian EIG not estimable</span></div></div>
    <div className="two-col active-columns"><section className="panel"><div className="panel-head"><div><div className="eyebrow">CANDIDATE EXPLORER</div><h2>Experiment alternatives</h2></div><span className="badge">persisted</span></div>
      <div className="filters"><label>Experiment type<select value={typeFilter} onChange={e => setTypeFilter(e.target.value)}><option>ALL</option><option>SIMULATED_ACQUISITION</option><option>MATCHED_INTERVENTION</option></select></label><label>Feasibility<select value={feasFilter} onChange={e => setFeasFilter(e.target.value)}><option>ALL</option><option>FEASIBLE</option><option>BUDGET_EXCEEDED</option><option>INFEASIBLE</option><option>NOT_SUPPORTED</option></select></label></div>
      <div className="table-wrap"><table><thead><tr><th>Action</th><th>Feasibility</th><th>Discrimination</th><th>Cost units</th><th>Utility</th></tr></thead><tbody>{filtered.map(c => <tr key={c.experiment_candidate_id} className={focus?.experiment_candidate_id === c.experiment_candidate_id ? 'selected-row' : ''} onClick={() => setSelected(c.experiment_candidate_id)}><td><button className="text-btn">{c.experiment_type.replaceAll('_', ' ')}</button><small>{c.research_question}</small></td><td>{c.feasibility_status}</td><td>{c.expected_information_value.heuristic.value.toFixed(2)}</td><td>{c.estimated_cost.experiment}</td><td>{c.decision_utility.value.toFixed(2)}</td></tr>)}</tbody></table></div>
      <div className="button-row"><button disabled={busy || !candidates.length} onClick={() => void action('Candidates ranked with explicit cost and risk', () => post(`/investigations/${rid}/experiments/rank`, {}))}>Rank candidates</button><button className="primary" disabled={busy || !focus || !executeCandidate} onClick={() => void action('Selected experiment executed and actual observations retrieved', () => post(`/investigations/${rid}/experiments/execute?candidate_id=${focus?.experiment_candidate_id}`, { idempotency_key: `user-${focus?.experiment_candidate_id}` }))}>Execute selected experiment</button><button disabled={busy || !history?.active_round.length} onClick={() => void action('Active investigation advanced and replanned', () => post(`/investigations/${rid}/active-rounds/advance`, {}))}>Advance one research round</button></div>
      {decision && <p className="active-rationale">Decision record {decision.selected_experiment_id ? `selected ${decision.selected_experiment_id}` : 'stopped'} · {decision.selection_reason}</p>}
    </section>
    <section className="panel"><div className="panel-head"><div><div className="eyebrow">EXPERIMENT DESIGN</div><h2>Predicted outcomes</h2></div></div>{focus ? <><div className="detail-list"><div><span>Source</span><strong>synthetic environment · {focus.world_id}</strong></div><div><span>Modality / regions</span><strong>{focus.selected_modality} · {focus.target_regions.join(', ')}</strong></div><div><span>Control</span><strong>{focus.experiment_type === 'MATCHED_INTERVENTION' ? 'executed as a separate matched branch' : 'baseline repeat'}</strong></div><div><span>Feasibility</span><strong>{focus.feasibility_status}</strong></div><div><span>Risk</span><strong>{focus.risk_assessment.index.toFixed(2)} · {focus.risk_assessment.clinical_risk}</strong></div></div>
      <div className="prediction-list">{focus.predicted_outcomes.map(p => <article key={p.prediction_id}><strong>{p.hypothesis_id}</strong><span>{p.predicted_outcome.description}</span><small>{p.uncertainty}</small></article>)}</div>
      <div className="active-value"><strong>Heuristic discrimination index · {focus.expected_information_value.heuristic.value.toFixed(3)}</strong><p>{focus.expected_information_value.heuristic.explanation}</p><small>Bayesian EIG · not estimable. {focus.expected_information_value.reason}</small></div>
      </> : <div className="state">Choose a hypothesis set and generate candidates.</div>}</section></div>
    <div className="two-col active-columns"><section className="panel"><div className="panel-head"><div><div className="eyebrow">RESOURCE LEDGER</div><h2>Budget state</h2></div></div>{budget ? <><div className="table-wrap"><table><thead><tr><th>Resource</th><th>Allocated</th><th>Reserved</th><th>Spent</th><th>Remaining</th></tr></thead><tbody>{Object.keys(budget.allocation).filter(k => k !== 'maximum_experiments' && k !== 'minimum_discrimination').map(k => <tr key={k}><td>{k}</td><td>{budget.allocation[k]}</td><td>{budget.reserved[k] ?? 0}</td><td>{budget.spent[k] ?? 0}</td><td>{budget.remaining[k]?.toFixed(2)}</td></tr>)}</tbody></table></div><div className="budget-track">{Object.keys(budget.remaining).map(k => <span key={k} style={{ width: `${Math.max(0, Math.min(100, 100 * (budget.allocation[k] ? budget.remaining[k] / budget.allocation[k] : 0)))}%` }} title={`${k}: ${budget.remaining[k]} remaining`}/>)}</div></> : <div className="state">Budget is created with candidate generation.</div>}</section>
      <section className="panel"><div className="panel-head"><div><div className="eyebrow">PREDICTED VERSUS ACTUAL</div><h2>Execution history</h2></div></div>{history?.experiment_execution.length ? history.experiment_execution.map(x => { const out = history.actual_outcome.find(y => y && y.provenance); return <article className="execution-item" key={x.experiment_id}><strong>{x.status} · {x.experiment_id}</strong><span>candidate {x.candidate_id}</span>{out && <><small>Actual provenance {out.provenance?.observation_ids.join(', ') || 'stored'}</small>{out.comparisons?.map(c => <small key={c.comparison_id}>Comparison {c.comparison_id} · matched streams {String(c.matched_random_streams)} · observations {Object.values(c.observation_ids).join(', ')}</small>)}</>}</article> }) : <div className="state">No active experiments have executed.</div>}
        <div className="active-rationale">Stopping decision · {stopping?.status || 'not yet available'}{stopping?.reason ? ` · ${stopping.reason}` : ''}</div>
      </section></div>
  </div>
}
