"""Observation-derived functional and predictive connectivity estimators."""
import warnings
import numpy as np
from scipy import stats, linalg
from sklearn.covariance import LedoitWolf


def bh_fdr(pvalues):
    p = np.asarray(pvalues,dtype=float)
    if np.any(~np.isfinite(p)) or np.any((p<0)|(p>1)):
        raise ValueError("P-values must be finite and within [0,1]")
    if not p.size:
        return p.copy()
    order = np.argsort(p)
    ranked = p[order]*len(p)/np.arange(1,len(p)+1)
    adjusted = np.minimum.accumulate(ranked[::-1])[::-1].clip(0,1)
    out = np.empty_like(p)
    out[order] = adjusted
    return out


def block_indices(n, length, rng):
    length = min(n,length)
    starts = rng.integers(0,n-length+1,size=int(np.ceil(n/length)))
    return np.concatenate([np.arange(i,i+length) for i in starts])[:n]


def correlation(x, method):
    n,p = x.shape
    weights = np.full((p,p),np.nan)
    counts = np.zeros((p,p),dtype=int)
    valid = np.isfinite(x)
    if method=="partial":
        keep = valid.sum(axis=0)>=max(10,int(.7*n))
        cols = np.flatnonzero(keep)
        if len(cols)>=2:
            rows = valid[:,cols].all(axis=1)
            if rows.sum()>=max(10,len(cols)+3):
                z = x[np.ix_(rows,cols)]
                sd = z.std(axis=0)
                if np.all(sd>1e-15):
                    cov = LedoitWolf().fit((z-z.mean(axis=0))/sd).precision_
                    denom = np.sqrt(np.outer(np.diag(cov),np.diag(cov)))
                    weights[np.ix_(cols,cols)] = -cov/denom
                    counts[np.ix_(cols,cols)] = int(rows.sum())
    else:
        for i in range(p):
            for j in range(i+1,p):
                mask = valid[:,i]&valid[:,j]
                count = int(mask.sum())
                counts[i,j]=counts[j,i]=count
                if count<10:
                    continue
                a,b = x[mask,i],x[mask,j]
                if method=="spearman":
                    a,b = stats.rankdata(a),stats.rankdata(b)
                if a.std()>1e-15 and b.std()>1e-15:
                    weights[i,j]=weights[j,i]=np.clip(np.corrcoef(a,b)[0,1],-1,1)
    np.fill_diagonal(weights,np.nan)
    np.fill_diagonal(counts,0)
    return weights,counts


def imaginary_coherence(x, fs, low, high, seconds):
    n,p = x.shape
    size = int(round(seconds*fs))
    if size<8 or n<3*size or high>=fs/2:
        return np.full((p,p),np.nan),np.zeros((p,p),int),None
    freq = np.fft.rfftfreq(size,1/fs)
    selected = (freq>=low)&(freq<=high)
    if not selected.any():
        return np.full((p,p),np.nan),np.zeros((p,p),int),None
    chunks = x[:n//size*size].reshape(-1,size,p)
    mask = np.isfinite(chunks).all(axis=1)
    chunks = np.where(mask[:,None,:],chunks,0)
    chunks -= chunks.mean(axis=1,keepdims=True)
    z = np.fft.rfft(chunks*np.hanning(size)[None,:,None],axis=1)[:,selected,:].transpose(0,2,1)
    def estimate(indices):
        zz, mm = z[indices], mask[indices].astype(float)
        cross = np.einsum("kif,kjf->ijf",zz,zz.conj(),optimize=True)
        power = np.einsum("kif,kj->ijf",abs(zz)**2,mm,optimize=True)
        denom = np.sqrt(power*power.transpose(1,0,2))
        with np.errstate(divide="ignore",invalid="ignore"):
            coh = np.abs(cross.imag)/denom
        with warnings.catch_warnings():
            warnings.simplefilter("ignore",RuntimeWarning)
            w = np.nanmean(coh,axis=2)
        counts = (mm.T@mm).astype(int)
        w[counts<3]=np.nan
        np.fill_diagonal(w,np.nan)
        np.fill_diagonal(counts,0)
        return w,counts
    w,counts = estimate(np.arange(len(z)))
    return w,counts,(len(z),estimate)


def intervals(samples, shape):
    if len(samples)<10:
        return {k:np.full(shape,np.nan) for k in ("low","high","se","support")}
    a = np.asarray(samples)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore",RuntimeWarning)
        return {"low":np.nanpercentile(a,2.5,axis=0),"high":np.nanpercentile(a,97.5,axis=0),
                "se":np.nanstd(a,axis=0,ddof=1),
                "support":np.where(np.isfinite(a).any(axis=0),np.sum(np.isfinite(a),axis=0)/len(a),np.nan)}


def functional(x, config, modality, step, unit):
    method = config.functional
    if method=="auto":
        method = "imag_coherence" if modality=="EEG" and unit=="s" else "pearson"
    if method=="none":
        return [],{"method":method,"status":"NOT_ESTIMABLE","reason":"Disabled"}
    if (modality=="EEG" and unit=="s" and method!="imag_coherence") or (modality=="fMRI" and method=="imag_coherence"):
        raise ValueError("Functional method is incompatible with modality")
    if method=="imag_coherence" and unit!="s":
        return [],{"method":method,"status":"NOT_ESTIMABLE","reason":"Synthetic ticks have no calibrated EEG frequency"}
    if config.window_seconds and unit!="s":
        raise ValueError("Window seconds require a recording with a calibrated time axis")
    width = min(len(x),int(round(config.window_seconds/step))) if config.window_seconds else len(x)
    if width<10:
        return [],{"method":method,"status":"NOT_ESTIMABLE","reason":"Window shorter than ten samples"}
    stride = max(1,int(round(width*(1-config.overlap))))
    starts = list(range(0,len(x)-width+1,stride))
    if len(starts)>20:
        raise ValueError("Configuration produces more than 20 windows")
    result = []
    rng = np.random.default_rng(config.seed)
    for start in starts:
        z = x[start:start+width]
        samples = []
        if method=="imag_coherence":
            if config.band_high>=1/step/2:
                raise ValueError("EEG band exceeds Nyquist")
            w,count,extra = imaginary_coherence(z,1/step,config.band_low,config.band_high,config.spectral_seconds)
            if extra:
                k,estimate = extra
                for _ in range(config.bootstrap):
                    samples.append(estimate(rng.integers(0,k,size=k))[0])
        else:
            w,count = correlation(z,method)
            for _ in range(config.bootstrap):
                samples.append(correlation(z[block_indices(len(z),config.block_size,rng)],method)[0])
        result.append({"start":start,"stop":start+width,"weights":w,"counts":count,
                       **intervals(samples,w.shape)})
    return result,{"method":method,"status":"COMPLETED" if any(np.isfinite(r["weights"]).any() for r in result)
        else "NOT_ESTIMABLE","uncertainty":"percentile block bootstrap" if method!="imag_coherence"
        else "non-overlapping spectral segment bootstrap",
        "limitations":["Dependence does not imply anatomical or causal connections.",
            "Task, motion, reference and sampling can influence estimates."]+
            (["Imaginary coherency reduces zero-lag sensitivity and does not remove all volume conduction."]
             if method=="imag_coherence" else []),
        "band_hz":[config.band_low,config.band_high] if method=="imag_coherence" else None}


def lag_design(x, lag):
    rows = np.arange(lag,len(x))
    good = np.isfinite(x[rows]).all(axis=1)
    for k in range(1,lag+1):
        good &= np.isfinite(x[rows-k]).all(axis=1)
    rows = rows[good]
    design = np.concatenate([x[rows-k] for k in range(1,lag+1)],axis=1)
    return design,x[rows],rows


def ridge_fit(x,y,alpha):
    design = np.column_stack([np.ones(len(x)),x])
    penalty = np.eye(design.shape[1])*alpha
    penalty[0,0]=0
    return linalg.solve(design.T@design+penalty,design.T@y,assume_a="pos")


def companion_radius(coef,p,lag):
    a = np.zeros((p*lag,p*lag))
    a[:p,:] = coef[1:].T
    if lag>1:
        a[p:,:-p] = np.eye(p*(lag-1))
    return float(np.max(np.abs(np.linalg.eigvals(a))))


def effective(x, config):
    p0 = x.shape[1]
    keep = np.flatnonzero((np.isfinite(x).sum(axis=0)>=max(40,int(.7*len(x)))) &
        (np.nan_to_num(np.nanstd(x,axis=0))>1e-15))
    reason = {"status":"NOT_ESTIMABLE","reason":"Insufficient complete lagged observations",
              "method":"ridge VAR","node_indices":keep.tolist()}
    if len(keep)<2 or len(keep)>32:
        return {},reason
    z = x[:,keep]
    candidates = []
    for lag in range(1,config.max_lag+1):
        a,b,idx = lag_design(z,lag)
        if len(a)<max(40,5*len(keep)*lag):
            continue
        split = int(.75*len(a))
        mean,sd = b[:split].mean(axis=0),b[:split].std(axis=0)
        if np.any(sd<1e-15):
            continue
        aa=(a-np.tile(mean,lag))/np.tile(sd,lag)
        bb=(b-mean)/sd
        coef=ridge_fit(aa[:split],bb[:split],config.ridge)
        error=float(np.mean((np.column_stack([np.ones(len(aa)-split),aa[split:]])@coef-bb[split:])**2))
        candidates.append((error,lag,a,b,idx))
    if not candidates:
        return {},reason
    error,lag,a,b,idx = min(candidates,key=lambda v:(v[0],v[1]))
    mean,sd = b.mean(axis=0),b.std(axis=0)
    aa=(a-np.tile(mean,lag))/np.tile(sd,lag)
    bb=(b-mean)/sd
    coef=ridge_fit(aa,bb,config.ridge)
    radius=companion_radius(coef,len(keep),lag)
    residual=bb-np.column_stack([np.ones(len(aa)),aa])@coef
    def expand(c):
        out=np.full((p0,p0),np.nan)
        out[np.ix_(keep,keep)]=c[1:].reshape(lag,len(keep),len(keep)).transpose(0,2,1).sum(axis=0)
        np.fill_diagonal(out,np.nan)
        return out
    rng=np.random.default_rng(config.seed)
    samples=[]
    stable=[]
    for _ in range(config.bootstrap):
        take=block_indices(len(aa),config.block_size,rng)
        c=ridge_fit(aa[take],bb[take],config.ridge)
        samples.append(expand(c))
        stable.append(companion_radius(c,len(keep),lag)<1)
    w=expand(coef)
    extra=intervals(samples,w.shape)
    return {"weights":w,"counts":np.where(np.isfinite(w),len(idx),0),**extra,
            "lag_coefficients":coef[1:].reshape(lag,len(keep),len(keep)).transpose(0,2,1)}, {
        "status":"EXPLORATORY_LOW_CONFIDENCE","method":"ridge VAR",
        "node_indices":keep.tolist(),"lag":lag,"ridge":config.ridge,"spectral_radius":radius,
        "stable":radius<1,"bootstrap_stable_fraction":float(np.mean(stable)) if stable else None,
        "heldout_mse":error,"residual_rmse":float(np.sqrt(np.mean(residual**2))),
        "samples":len(idx),"selection":"chronological 75/25 holdout MSE",
        "semantics":"Sum of standardised lag coefficients, target rows and source columns",
        "limitations":["Directed prediction depends on model order, sampling and omitted variables.",
                       "BOLD haemodynamics and task effects limit neural interpretation.",
                       "Predictive coefficients do not establish biological causality."]}


def network_metrics(w, directed=False):
    finite=np.isfinite(w)
    return [{"index":i,"degree":int(finite[i].sum()) if finite[i].any() else None,
        "positive_strength":float(np.nansum(np.maximum(w[i],0))) if finite[i].any() else None,
        "negative_strength":float(np.nansum(np.minimum(w[i],0))) if finite[i].any() else None,
        **({"out_degree":int(finite[:,i].sum()),"out_strength":float(np.nansum(w[:,i]))} if directed else {})}
        for i in range(len(w))]
