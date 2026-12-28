"""Linear Gaussian filtering and RTS smoothing using observations only."""
import numpy as np


def kalman_smooth(y, gains, offsets, a, q, r):
    n,p = y.shape
    A = np.eye(p)*a
    Q = np.eye(p)*q
    means = np.zeros((n,p))
    predicted = np.zeros((n,p))
    post = np.zeros((n,p,p))
    prior = np.zeros((n,p,p))
    residual = np.full_like(y,np.nan)
    m = np.zeros(p)
    P = np.eye(p)*q/(1-a*a)
    eye = np.eye(p)
    for t in range(n):
        if t:
            m,P = A@m,A@P@A.T+Q
        predicted[t],prior[t] = m,P
        idx = np.flatnonzero(np.isfinite(y[t]) & np.isfinite(gains[t]) & (abs(gains[t])>1e-12))
        if len(idx):
            H = eye[idx]*gains[t,idx,None]
            innovation = y[t,idx]-offsets[t,idx]-H@m
            S = H@P@H.T+np.eye(len(idx))*r
            K = np.linalg.solve(S,H@P).T
            m = m+K@innovation
            J = eye-K@H
            P = J@P@J.T+K@(np.eye(len(idx))*r)@K.T
            residual[t,idx] = innovation
        means[t],post[t] = m,(P+P.T)/2
    smooth, covariance = means.copy(),post.copy()
    for t in range(n-2,-1,-1):
        G = np.linalg.solve(prior[t+1],A@post[t]).T
        smooth[t] = means[t]+G@(smooth[t+1]-predicted[t+1])
        P = post[t]+G@(covariance[t+1]-prior[t+1])@G.T
        covariance[t]=(P+P.T)/2
    fitted = gains*smooth+offsets
    errors = np.where(np.isfinite(y),y-fitted,np.nan)
    return {"state":smooth,"covariance":covariance,"prediction":predicted,
            "prediction_covariance":prior,"filtered":means,"residual":errors,"innovation":residual}


def reconstruct(data, config):
    info = data["info"]
    if not config.latent or not info["simulated"] or info["modality"]!="fMRI":
        return {},{"status":"NOT_ESTIMABLE","reason":
            "Regional neural reconstruction requires a supported synthetic regional measurement model."}
    settings = info.get("acquisition_configuration")
    if not settings or not info.get("session_index") or settings.get("modality")!="fMRI":
        return {},{"status":"NOT_ESTIMABLE","reason":"Measurement configuration is unavailable."}
    y=data["values"]
    n,p=y.shape
    gains=np.empty_like(y)
    offsets=np.empty_like(y)
    changes=sorted(info.get("configuration_changes") or [],key=lambda c:c["time"])
    for k in range(n):
        t=(info["session_index"]-1)*n+k
        current=settings
        for change in changes:
            if change["time"]<=t:
                current=change["new"]
        gains[k,:]=current.get("gain",1)*(1+current.get("gain_drift",0)*t)
        offsets[k,:]=current.get("offset",0)+current.get("drift",0)*t
    arrays=kalman_smooth(y,gains,offsets,config.assumed_transition,
                         config.process_variance,config.measurement_variance)
    return arrays,{"status":"EXPLORATORY","method":"linear Gaussian Kalman filter and RTS smoother",
        "transition":"assumed scalar times identity; no simulator transition is read",
        "measurement":"documented simulated regional gain and offset, time dependent",
        "transition_scalar":config.assumed_transition,"process_variance":config.process_variance,
        "measurement_variance":config.measurement_variance,
        "missing":"filter predicts through missing measurements; smoother uses later observations",
        "minimum_covariance_eigenvalue":float(min(np.linalg.eigvalsh(p).min() for p in arrays["covariance"])),
        "limitations":["Posterior covariance is conditional on the assumed model and variances.",
                       "The simulated regional state is not a reconstruction of real neuronal activity."]}
