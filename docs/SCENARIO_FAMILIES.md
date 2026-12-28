# Scenario families

The generator defines twelve deterministic synthetic families: clean baseline; biological dynamics change; acquisition gain confound; combined dynamics and gain; high noise/MNAR missingness; participant dropout; corrupted observation; intervention/control perturbation; intentionally ambiguous labels; constrained budgets; recoverable tool failure; and repeated observations from one participant to expose dependence assumptions.

Each scenario uses two participants, three sessions and eight atlas regions. Difficulty changes measurement noise and event magnitude/seed offset. A public manifest reports synthetic origin, visible observations, budgets and hashes, but withholds the family, event list, labels and truth arrays. The opaque truth reference is not an oracle API and cannot be resolved by investigator tools. Scenario configs are immutable; repeat requests with identical family/seed/difficulty/split return the stored scenario.

The intervention/control and evidence-dependence labels describe generated challenges, not guaranteed agent behaviors. Evaluations that lack compatible evidence report NOT_EVALUABLE.

Split is metadata and seed derivation input, not authorization. Held-out evaluation is meaningful only when an external harness controls scenario assignment and withholds generator access from the evaluated agent.

