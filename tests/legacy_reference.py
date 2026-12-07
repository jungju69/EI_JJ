"""Copie fidèle des fonctions de calcul du script d'origine (ei_light.py) — référence de non-régression."""
import numpy as np
from scipy.signal import periodogram, iirnotch, filtfilt


def compute_er_series(data, sfreq, win_pts, step_pts, lf_band, hf_band, ratio_mode="HF/LF"):
    n_ch, n_samples = data.shape
    win_pts = max(8, int(win_pts)); step_pts = max(1, int(step_pts))
    starts = np.arange(0, n_samples - win_pts + 1, step_pts)
    times_er = (starts + win_pts / 2.0) / sfreq
    freqs = np.fft.rfftfreq(win_pts, d=1.0 / sfreq)
    m_lf = (freqs >= lf_band[0]) & (freqs < lf_band[1])
    m_hf = (freqs >= hf_band[0]) & (freqs <= min(hf_band[1], sfreq / 2.0))
    er = np.zeros((n_ch, len(starts)))
    hann = np.hanning(win_pts)
    for w_idx, s in enumerate(starts):
        _, psd = periodogram(data[:, s:s + win_pts], fs=sfreq, window=hann, axis=1)
        e_lf = psd[:, m_lf].sum(axis=1); e_hf = psd[:, m_hf].sum(axis=1)
        er[:, w_idx] = e_hf / np.maximum(e_hf + e_lf, 1e-18) if ratio_mode == "HF/(HF+LF)" else e_hf / np.maximum(e_lf, 1e-18)
    return times_er, er


def page_hinkley_detect(er_1d, bias=0.5, threshold=15.0):
    n_pts = len(er_1d)
    u_vec = np.zeros(n_pts); u_min = np.zeros(n_pts)
    cumsum_er, u_curr, min_curr = 0.0, 0.0, 0.0
    idx_na = None
    for n in range(n_pts):
        cumsum_er += er_1d[n]
        u_curr += (er_1d[n] - (cumsum_er / (n + 1)) - bias)
        u_vec[n] = u_curr
        if u_curr < min_curr: min_curr = u_curr
        u_min[n] = min_curr
        if idx_na is None and (u_curr - min_curr) > threshold: idx_na = n
    un_diff = u_vec - u_min
    if idx_na is None: return None, un_diff
    return int(np.argmin(u_vec[:idx_na + 1])), un_diff


def compute_ei_from_onsets(times_er, er, nd_times, bad_mask, H_sec=5.0, decay_sec=1.0):
    n_ch = er.shape[0]
    valid_nds = [t for i, t in enumerate(nd_times) if not bad_mask[i] and t is not None and not np.isnan(t)]
    if not valid_nds: return np.zeros(n_ch), np.zeros(n_ch), None
    n0 = min(valid_nds); ei_raw = np.zeros(n_ch)
    for i, nd in enumerate(nd_times):
        if bad_mask[i] or nd is None or np.isnan(nd): continue
        mask_h = (times_er >= nd) & (times_er <= nd + H_sec)
        if np.any(mask_h): ei_raw[i] = np.sum(er[i, mask_h]) / (nd - n0 + decay_sec)
    mx = np.max(ei_raw)
    return ei_raw, (ei_raw / mx if mx > 0 else np.zeros(n_ch)), n0
