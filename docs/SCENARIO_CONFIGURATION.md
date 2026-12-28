# Scenario configuration

Create a longitudinal world with POST /api/worlds/longitudinal. The request contains a config object with the Increment 1 fields plus variation, evolution, drift, dropout probability and resource budgets. The optional demo schedule provides example events. Session count and tick count retain the existing bounds.

Events can be scheduled at an absolute tick, a session boundary or after another event. Events at the same tick execute by priority and identifier. Later ordered writes to the same parameter win and the history records the conflict. Events cannot be inserted in the past. Advance executes the schedule up to the requested exclusive tick.

Acquisition configurations are versioned per participant and modality. Technical events change measurement settings. Biological events change the transition or input. Availability and integrity events change observation status and masks. All are simulated.

## Example

~~~json
{
  "config": {
    "seed": 42,
    "participants": 4,
    "sessions": 3,
    "regions": 16,
    "time_steps": 160,
    "participant_variation": 0.15,
    "session_evolution": 0.015,
    "dropout_probability": 0.1,
    "missingness": "MAR"
  },
  "demo_schedule": true,
  "initial_sessions": 1
}
~~~

MCAR draws independently of participant state. MAR scales the probability by the recorded participant measurement-variability parameter. MNAR scales it by the magnitude of the first latent region. Probabilities are capped at one. Explicit missingness events carry a reason and mechanism.

Acquisition noise and drift are measured in arbitrary simulation units. A sampling interval is an integer number of ticks. Gain drift changes signal scale with elapsed ticks. The BOLD resolution parameter changes simulated noise scaling. Volume dimensions are descriptive metadata in this regional model.

Separate SHA-256-derived random streams cover topology, participants, baseline, session evolution, process noise, measurement noise, missingness and corruption. Comparisons reuse the same participant and tick streams across branches. Replaying `POST /api/worlds/{id}/replay` compares scientific hashes with the stored snapshot.
