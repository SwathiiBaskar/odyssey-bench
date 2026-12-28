"""Deterministic, gap-aware modality processing and descriptive quality."""
import warnings
import numpy as np
from scipy import signal, integrate
from scipy.stats import gamma


def segments(mask):
    edges = np.diff(np.r_[False, mask, False].astype(int))
    return zip(np.flatnonzero(edges==1), np.flatnonzero(edges==-1))


def task_design(events, time, tr):
    if not events:
        return np.empty((len(time),0)), []
    dt = min(.1, tr/16)
    grid = np.arange(0, max(float(time[-1])+tr, tr)+32, dt)
    htime = np.arange(0,32,dt)
    h = gamma.pdf(htime,6)-gamma.pdf(htime,16)/6
    h /= max(np.abs(h).sum(),1e-12)
    names = sorted({e["trial_type"] for e in events})
    columns = []
    for name in names:
        box = np.zeros(len(grid))
        for e in events:
            if e["trial_type"]==name:
                start = max(0,int(np.floor(e["onset"]/dt)))
                stop = min(len(grid),max(start+1,int(np.ceil((e["onset"]+e["duration"])/dt))))
                box[start:stop] = 1
        convolved = signal.fftconvolve(box,h)[:len(grid)]
        columns.append(np.interp(time,grid,convolved))
    return np.column_stack(columns), names


def filter_gaps(values, valid, sos, notes):
    out = np.full_like(values,np.nan)
    skipped = 0
    for j in range(values.shape[1]):
        for a,b in segments(valid[:,j]):
            try:
                out[a:b,j] = signal.sosfiltfilt(sos,values[a:b,j])
            except ValueError:
                skipped += 1
    if skipped:
        notes.append(f"{skipped} short segments could not be filtered and remain missing.")
    return out


def bold_process(data, config):
    info = data["info"]
    raw, time = data["values"], data["time"]
    tr = info["step"]
    fs = 1/tr
    if any(v is not None and v>=fs/2 for v in (config.bold_high_pass,config.bold_low_pass)):
        raise ValueError("BOLD filter cutoff must be below the TR Nyquist frequency")
    valid = np.isfinite(raw)
    notes = []
    task, names = task_design(info["events"],time,tr)
    columns = [np.ones(len(raw))]
    if config.detrend:
        columns.append(np.linspace(-1,1,len(raw)))
    nuisance = np.column_stack(columns)
    motion = data["motion"]
    if config.motion_regression:
        if motion is not None and motion.shape==(len(raw),6) and np.isfinite(motion).all():
            nuisance = np.column_stack([nuisance,motion])
        else:
            notes.append("Motion regressors unavailable for this observation.")
    use_task = config.task_regression and bool(names)
    if info.get("task") and not names:
        notes.append("Task events unavailable; task effects remain in the signal.")
    design = np.column_stack([nuisance,task]) if use_task else nuisance
    residual = np.full_like(raw,np.nan)
    fitted = np.full_like(raw,np.nan)
    for j in range(raw.shape[1]):
        mask = valid[:,j]
        if mask.sum()<=design.shape[1]+2:
            continue
        beta = np.linalg.lstsq(design[mask],raw[mask,j],rcond=None)[0]
        residual[mask,j] = raw[mask,j]-design[mask]@beta
        fitted[mask,j] = task[mask]@beta[-len(names):] if use_task else 0
    if not use_task:
        notes.append("Connectivity includes any unmodelled task effects.")
    if info.get("task"):
        notes.append("Task recording. Residuals depend on the assumed canonical HRF.")
    processed = residual.copy()
    low, high = config.bold_high_pass,config.bold_low_pass
    if low or high:
        kind = "bandpass" if low and high else "highpass" if low else "lowpass"
        cutoff = [low,high] if low and high else low or high
        sos = signal.butter(2,cutoff,btype=kind,fs=fs,output="sos")
        processed = filter_gaps(processed,np.isfinite(processed),sos,notes)
    if config.standardize:
        for j in range(processed.shape[1]):
            mask = np.isfinite(processed[:,j])
            if mask.sum()>1:
                sd = processed[mask,j].std(ddof=1)
                if sd>0:
                    processed[mask,j] = (processed[mask,j]-processed[mask,j].mean())/sd
                else:
                    processed[mask,j] = np.nan
    return {"raw":raw,"processed":processed,"task_fit":fitted,"residual":residual,"time":time}, {
        "warnings":notes,"task_regressors":names if use_task else [],"design_columns":design.shape[1],
        "task_model":"canonical double-gamma HRF" if use_task else "not fitted",
        "units":"z-score" if config.standardize else info.get("data_units") or (
            "arbitrary simulation units" if info["simulated"] else "source intensity"),
        "order":"OLS nuisance and task, gap-aware Butterworth, optional standardisation"}


def eeg_process(data, config):
    import mne
    raw = data["values"]
    if data["info"]["time_unit"]=="tick":
        processed=raw.copy()
        if config.detrend:
            for j in range(raw.shape[1]):
                mask=np.isfinite(raw[:,j])
                if mask.sum()>2:
                    t=data["time"][mask]
                    processed[mask,j]-=np.polyval(np.polyfit(t,raw[mask,j],1),t)
        return {"raw":raw,"processed":processed,"time":data["time"]}, {
            "warnings":["Simulated sensor samples use ticks. Hz filtering and spectral analysis are unavailable."],
            "units":"arbitrary simulation units","sampling_frequency":None,
            "order":"optional linear detrending in tick space"}
    fs = 1/data["info"]["step"]
    for f in (config.eeg_high_pass,config.eeg_low_pass,config.eeg_notch):
        if f is not None and f>=fs/2:
            raise ValueError("EEG filter frequency must be below Nyquist")
    notes = ["Sensor-space signals. Regional reconstruction requires verified electrode positions and a forward model."]
    processed = raw.copy()
    if config.eeg_reference=="average":
        with warnings.catch_warnings():
            warnings.simplefilter("ignore",RuntimeWarning)
            processed -= np.nanmean(processed,axis=1,keepdims=True)
    if config.eeg_high_pass or config.eeg_low_pass or config.eeg_notch:
        out = np.full_like(processed,np.nan)
        skipped = 0
        for j in range(processed.shape[1]):
            for a,b in segments(np.isfinite(processed[:,j])):
                if b-a<32:
                    skipped += 1
                    continue
                x = processed[a:b,j]
                try:
                    if config.eeg_notch:
                        x = mne.filter.notch_filter(x,fs,[config.eeg_notch],method="iir",verbose="ERROR")
                    if config.eeg_high_pass or config.eeg_low_pass:
                        x = mne.filter.filter_data(x,fs,config.eeg_high_pass,config.eeg_low_pass,
                                                   method="iir",verbose="ERROR")
                    out[a:b,j] = x
                except ValueError:
                    skipped += 1
        processed = out
        if skipped:
            notes.append(f"{skipped} short segments could not be filtered and remain missing.")
    if config.detrend:
        for j in range(processed.shape[1]):
            for a,b in segments(np.isfinite(processed[:,j])):
                if b-a>=3:
                    processed[a:b,j]=signal.detrend(processed[a:b,j],type="linear")
    time = data["time"]
    if config.eeg_resample:
        if config.eeg_resample>fs or (config.eeg_low_pass and config.eeg_low_pass>=config.eeg_resample/2):
            raise ValueError("Resampling must downsample with low-pass below the new Nyquist")
        if not np.isfinite(processed).all():
            raise ValueError("Resampling with missing samples is unsupported")
        processed = mne.filter.resample(processed,up=config.eeg_resample,down=fs,axis=0,verbose="ERROR")
        time = np.arange(len(processed))/config.eeg_resample
        fs = config.eeg_resample
        raw = mne.filter.resample(raw,up=config.eeg_resample,down=1/data["info"]["step"],axis=0,verbose="ERROR")
    return {"raw":raw,"processed":processed,"time":time}, {
        "warnings":notes,"units":"V","sampling_frequency":fs,
        "order":"optional average reference, gap-aware MNE IIR notch and bandpass, optional linear detrending and anti-alias resampling"}


def quality(arrays, info, processing):
    x = arrays["processed"]
    labels = info["node_ids"]
    fs = 1/(np.median(np.diff(arrays["time"]))) if len(arrays["time"])>1 else None
    nodes = []
    source_regions={r["region_id"]:r for r in (info.get("quality_metrics") or {}).get("regions",[])
                    if "region_id" in r}
    source_channels={r["channel"]:r for r in (info.get("extended_qc") or {}).get("channels",[])
                     if "channel" in r}
    for j,name in enumerate(labels):
        v = x[:,j]
        finite = v[np.isfinite(v)]
        row = {"id":name,"valid_samples":len(finite),"coverage":len(finite)/len(v),
            "sd":float(finite.std()) if len(finite)>1 else None,
            "flat":bool(len(finite)>1 and finite.std()<1e-12)}
        if info["modality"]=="fMRI":
            row["source_spatial_quality"]=source_regions.get(name)
            row["spatial_review"]=(info.get("quality_metrics") or {}).get("spatial_review","Unavailable")
        if info["modality"]=="EEG" and info["time_unit"]=="s":
            row["source_channel_quality"]=source_channels.get(name)
            powers = []
            for a,b in segments(np.isfinite(v)):
                if b-a>=max(32,int(fs)):
                    f,p = signal.welch(v[a:b],fs=fs,nperseg=min(256,b-a))
                    powers.append((f,p))
            row["line_power_fraction"] = {}
            for hz in (50,60):
                ratios = [float(p[np.abs(f-hz)<=1].sum()/p.sum()) for f,p in powers
                          if hz<fs/2 and p.sum()>0]
                row["line_power_fraction"][str(hz)] = float(np.mean(ratios)) if ratios else None
            row["high_amplitude_samples"] = int((np.abs(finite)>150e-6).sum())
            row["baseline_mean_volts"] = float(finite.mean()) if len(finite) else None
            row["band_power_v2"] = {
                name: float(np.mean([integrate.trapezoid(p[(f>=lo)&(f<=hi)],f[(f>=lo)&(f<=hi)])
                                     for f,p in powers if np.sum((f>=lo)&(f<=hi))>1]))
                if any(np.sum((f>=lo)&(f<=hi))>1 for f,p in powers) else None
                for name,lo,hi in (("delta",1,4),("theta",4,8),("alpha",8,13),("beta",13,30),("gamma",30,45))}
            row["baseline_slope_v_per_s"] = float(np.polyfit(arrays["time"][np.isfinite(v)],finite,1)[0]) if len(finite)>2 else None
        nodes.append(row)
    return {"nodes":nodes,"valid_fraction_by_time":np.isfinite(x).mean(axis=1).tolist(),
        "source_quality":info.get("quality_metrics") or info.get("source_quality") or {},
        "acquisition_metadata":info.get("acquisition_metadata") or {},
        "extended_source_qc":{k:v for k,v in (info.get("extended_qc") or {}).items() if k!="channels"},
        "missingness":info.get("missingness_summary") or {"invalid_cells":int((~np.isfinite(x)).sum())},
        "spatial_review":(info.get("quality_metrics") or {}).get("spatial_review"),
        "definitions":{"coverage":"finite processed samples / original output samples",
            "flat":"SD below 1e-12 in output units","high_amplitude":"absolute EEG amplitude > 150 µV",
            "line_power_fraction":"Welch power within ±1 Hz divided by total power, per contiguous segment",
            "band_power_v2":"Welch PSD integrated over frequency, averaged across contiguous segments",
            "baseline_slope_v_per_s":"OLS slope of processed EEG against time"},
        "warnings":processing["warnings"]}


def spectrum(x, fs):
    """Welch PSD over contiguous segments, weighted by segment length."""
    estimates = []
    for a,b in segments(np.isfinite(x)):
        if b-a>=256:
            f,p=signal.welch(x[a:b],fs=fs,nperseg=256)
            estimates.append((b-a,p))
    if not estimates:
        return {"status":"NOT_ESTIMABLE","reason":"No contiguous segment of 256 samples."}
    return {"status":"COMPLETED","frequency_hz":f,
            "power_v2_per_hz":np.average([p for _,p in estimates],axis=0,weights=[n for n,_ in estimates])}


def frame_quality(data, arrays):
    """Keep source indexing and distinguish voxel QC from regional summaries."""
    x=arrays["processed"]
    result={"valid_fraction":np.isfinite(x).mean(axis=1)}
    n=len(x)
    if data["info"]["modality"]=="fMRI":
        result["source_dvars"]=data.get("dvars")
        status=data.get("frame_status")
        result["source_status"]=status.tolist() if status is not None else None
        raw=arrays["raw"]
        delta=np.diff(raw,axis=0)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore",RuntimeWarning)
            result["regional_rms_change"]=np.r_[np.nan,np.sqrt(np.nanmean(delta**2,axis=1))]
            result["regional_tsnr"]=np.nanmean(raw,axis=0)/np.nanstd(raw,axis=0)
        result["motion_available"]=data.get("motion") is not None
        motion=data.get("motion")
        if motion is not None and motion.shape==(n,6) and np.isfinite(motion).all():
            change=np.abs(np.diff(motion,axis=0))
            result["framewise_displacement_mm"]=np.r_[np.nan,change[:,:3].sum(axis=1)+50*change[:,3:].sum(axis=1)]
    elif data["info"]["time_unit"]=="s":
        result["high_amplitude_fraction"]=(np.abs(x)>150e-6).sum(axis=1)/x.shape[1]
    result["sample_index"]=np.arange(n)
    return result
