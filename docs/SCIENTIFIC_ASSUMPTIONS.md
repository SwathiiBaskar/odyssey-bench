# Scientific assumptions

The world is a synthetic linear stochastic system at region resolution. It does not simulate individual neurons, anatomy, clinical conditions or measured human connectivity.

For each participant, a symmetric nonnegative structural matrix is generated with a zero diagonal. Edge weights are dimensionless synthetic pathway strengths. Its support is shared across the world and weights vary by participant. Structural matrices remain fixed across that participant's sessions.

A separate directed transition matrix is sampled independently of structural edges. Off-diagonal coefficients encode signed influence from column to row. Diagonal coefficients describe intrinsic persistence and are omitted from graph drawings. They are not anatomical self-connections. Session perturbations preserve the sampled support.

The model is x(t+1) = A x(t) + epsilon(t), with independent Gaussian process noise. The spectral radius of A is computed and, when above 0.85, the whole matrix is scaled to 0.85. This guarantees asymptotic stability for the discrete linear model. Finite trajectories remain stochastic.

The atlas is a subset of Schaefer 2018 100-parcel, 7-network cortical labels and published FSL MNI152 RAS centroids. The hemisphere/network grouping is a navigation layer derived from atlas names. It is not a complete anatomical hierarchy. The simulator uses the first configured number of entries in a fixed balanced ordering.

The generator does not produce modality observations. Real MRI and EEG cannot establish the hidden transition matrix. Functional association and causal influence require different evidence and assumptions.

## Atlas source

[CBIG Schaefer 2018 centroid table](https://raw.githubusercontent.com/ThomasYeoLab/CBIG/master/stable_projects/brain_parcellation/Schaefer2018_LocalGlobal/Parcellations/MNI/Centroid_coordinates/Schaefer2018_100Parcels_7Networks_order_FSLMNI152_1mm.Centroid_RAS.csv) supplies the parcel names, label indices and coordinates used here. Cite Schaefer et al., Cerebral Cortex 2018, DOI 10.1093/cercor/bhx179.

