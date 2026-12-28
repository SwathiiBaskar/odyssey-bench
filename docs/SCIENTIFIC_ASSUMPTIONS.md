# Scientific assumptions

The world is a synthetic linear stochastic system at region resolution. It does not simulate individual neurons, anatomy, clinical conditions or measured human connectivity.

For each participant, a symmetric nonnegative structural matrix is generated with a zero diagonal. Edge weights are dimensionless synthetic pathway strengths. Its support is shared across the world and weights vary by participant. Structural matrices remain fixed across that participant's sessions.

A separate directed transition matrix is sampled independently of structural edges. Off-diagonal coefficients encode signed influence from column to row. Diagonal coefficients describe intrinsic persistence and are omitted from graph drawings. They are not anatomical self-connections. Session perturbations preserve the sampled support.

The model is x(t+1) = A x(t) + epsilon(t), with independent Gaussian process noise. The spectral radius of A is computed and, when above 0.85, the whole matrix is scaled to 0.85. This guarantees asymptotic stability for the discrete linear model. Finite trajectories remain stochastic.

The atlas is a subset of Schaefer 2018 100-parcel, 7-network cortical labels and published FSL MNI152 RAS centroids. The hemisphere/network grouping is a navigation layer derived from atlas names. It is not a complete anatomical hierarchy. The simulator uses the first configured number of entries in a fixed balanced ordering.

The generator does not produce recorded modality observations. Real MRI and EEG cannot establish the hidden transition matrix. Functional association and causal influence require different evidence and assumptions.

The real fMRI route maps atlas labels onto raw BOLD using affine and rigid registration. It requires visual review and lacks motion and distortion correction. Regional averages are source intensity measurements. EEG channels are sensor-space measurements from an independent dataset. Quality statistics are descriptive and do not establish neural measurement uncertainty. See FMRI_PROCESSING.md and QUALITY_AND_UNCERTAINTY.md.

## Atlas source

[CBIG Schaefer 2018 centroid table](https://raw.githubusercontent.com/ThomasYeoLab/CBIG/master/stable_projects/brain_parcellation/Schaefer2018_LocalGlobal/Parcellations/MNI/Centroid_coordinates/Schaefer2018_100Parcels_7Networks_order_FSLMNI152_1mm.Centroid_RAS.csv) supplies the parcel names, label indices and coordinates used here. Cite Schaefer et al., Cerebral Cortex 2018, DOI 10.1093/cercor/bhx179.

## Longitudinal assumptions

The synthetic model uses stable linear dynamics with participant random effects and small session changes. The 0.85 spectral-radius cap is a numerical modelling constraint. Structural connectivity is fixed across effective-dynamics interventions. Measurement gain, offset, drift and noise are separate from process noise. Missingness mechanisms are simulation assumptions, not properties inferred from real datasets. Independent real EEG and fMRI recordings do not form a paired cohort.
# Increment 4 assumptions

Functional connectivity measures statistical dependence. Regional VAR coefficients describe model-dependent prediction. Structural connectivity requires anatomical evidence. Real BOLD is task dependent and real EEG remains in sensor space. Synthetic reconstruction assumes linear Gaussian dynamics and a documented observation mapping. See SIGNAL_PROCESSING.md, CONNECTIVITY_METHODS.md and LATENT_STATE_RECONSTRUCTION.md.


## Increment 5 evidence interpretation

Evidence relationships represent a recorded interpretation of a specific version. They do not establish truth. Shared ancestry limits claims of independence. The demonstration selects a threshold after observing two estimates and has no confirmatory or population-level interpretation. Metadata corrections do not alter raw signals. Human review and reanalysis remain necessary.


## Increment 6 investigator

The reference policy describes recorded observations and existing estimates. Functional relationships are associative. Directed and reconstructed estimates retain their model assumptions and exploratory status. Comparisons require compatible methods and matching nodes within the same participant. No independent datasets are treated as paired participants.


## Increment 7

Reasoning is exploratory. A point-estimate sign can contradict a descriptive sign proposition without establishing a significant change. Acquisition gain alone cannot change Pearson correlation under constant positive scaling. Causal attribution remains unsupported without identification assumptions.

## Active investigation assumptions

Predictions are qualitative because calibrated action-conditioned outcome likelihoods are unavailable. The heuristic discrimination index is not Bayesian information gain. Synthetic intervention comparisons do not establish clinical or population causality.
