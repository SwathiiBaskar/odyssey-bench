# Expected Information Gain

For hypotheses `H` with prior `p(h)` and an experiment `e` with calibrated outcome likelihood `p(y | h,e)`, the expected information gain is

`EIG(e) = H(H) - sum_y p(y | e) H(H | y,e)`

where `p(y | e) = sum_h p(y | h,e)p(h)` and `H(H) = -sum_h p(h) log2 p(h)`. Equivalently, `EIG(e) = sum_h,y p(h)p(y | h,e) log2(p(y | h,e)/p(y | e))`, in bits.

This project does not yet have calibrated priors and outcome likelihoods for the qualitative Increment 7 hypotheses. Therefore Bayesian EIG is stored as null with `NOT_ESTIMABLE`; no numerical EIG is claimed.

The implemented fallback is the `heuristic_discrimination_index`. Given `n` hypotheses and a qualitative predicted signature `s_i(e)` per hypothesis, it is

`D(e) = [1 / choose(n,2)] sum_{i<j} 1[s_i(e) != s_j(e)]`.

It is bounded in `[0,1]`, deterministic for a fixed prediction set, and counts the fraction of hypothesis pairs with different qualitative signatures. It has no probabilistic interpretation and is not an information-gain estimate. Identical signatures yield zero. Missing or incompatible predictions require abstention or candidate rejection; the implementation does not manufacture likelihoods.
