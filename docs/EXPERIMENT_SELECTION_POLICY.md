# Experiment Selection Policy

Ranking first removes candidates that are infeasible or unaffordable. Among remaining candidates it sorts by a transparent utility:

`U(e) = D(e) - lambda * C_experiment(e) - mu * R(e)`

where `D` is the qualitative discrimination index, `C_experiment` is a configured resource-unit cost, and `R` is a separate risk index. Current defaults are `lambda = 0.02` and `mu = 0.1`. Utility is not EIG and is not a probability. Acquisition and processing costs are also independently checked against their own budget dimensions.

Ties are resolved by lower experiment cost and then candidate ID. Selection records list alternatives, rejected IDs, decision criteria, budget state and rationale. The minimum discrimination setting is applied by the stopping decision. The current policy does not quantify statistical dependence in a Bayesian EIG model; shared ancestry and qualitative Increment 7 dependence records remain visible in the evidence/reasoning layer.

This is an explicit engineering policy for the available qualitative model. It does not claim that utility is a scientifically calibrated decision improvement.
