"""Traitement du signal et moteur Bartolomei et al. (Brain, 2008) — vectorisé NumPy/SciPy."""
from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.fft import rfft
from scipy.signal import iirnotch, sosfiltfilt, spectrogram, tf2sos


# ----------------------------------------------------------------------------- filtrage
def notch_filter(data, fs, f0=50.0, q=30.0, cancelled=None):
    """Notch f0 + harmoniques (SOS, zéro-phase). data: (n_ch, n) -> float32."""
    nyq = fs / 2.0
    freqs = np.arange(f0, nyq - 1.0, f0)
    if len(freqs) == 0:
        return data.astype(np.float32, copy=False)
    sos = np.vstack([tf2sos(*iirnotch(f, q, fs)) for f in freqs])
    out = np.empty(data.shape, np.float32)
    for c0 in range(0, data.shape[0], 16):
        if cancelled and cancelled():
            raise InterruptedError
        out[c0:c0 + 16] = sosfiltfilt(sos, data[c0:c0 + 16].astype(np.float64), axis=1)
    return out


# ----------------------------------------------------------------------------- ER
def compute_er(data, fs, win_pts, step_pts, lf_band, hf_band, ratio_mode="HF/LF",
               progress=None, cancelled=None):
    """ER[n] par fenêtre glissante (Hann, détrend constant). Retourne (times_rel, er float32)."""
    x = np.ascontiguousarray(data, dtype=np.float32)
    n_ch, n_samples = x.shape
    win = max(8, int(win_pts))
    step = max(1, int(step_pts))
    if n_samples < win:
        raise ValueError("La fenêtre FFT (Window size [pts]) dépasse la durée du signal.")

    freqs = np.fft.rfftfreq(win, d=1.0 / fs)
    m_lf = np.where((freqs >= lf_band[0]) & (freqs < lf_band[1]))[0]
    m_hf = np.where((freqs >= hf_band[0]) & (freqs <= min(hf_band[1], fs / 2.0)))[0]
    if len(m_lf) == 0 or len(m_hf) == 0:
        raise ValueError("Bandes LF ou HF invalides pour cette résolution fréquentielle.")
    lf = slice(m_lf[0], m_lf[-1] + 1)
    hf = slice(m_hf[0], m_hf[-1] + 1)

    view = sliding_window_view(x, win, axis=1)[:, ::step]        # vue, aucune copie
    n_win = view.shape[1]
    hann = np.hanning(win).astype(np.float32)
    er = np.empty((n_ch, n_win), np.float32)
    chunk = max(1, int(2e7 // (n_ch * win)))
    for c0 in range(0, n_win, chunk):
        if cancelled and cancelled():
            raise InterruptedError
        seg = view[:, c0:c0 + chunk]
        seg = (seg - seg.mean(-1, keepdims=True)) * hann
        sp = rfft(seg, axis=-1, workers=-1)
        p = sp.real ** 2 + sp.imag ** 2
        e_lf = p[..., lf].sum(-1)
        e_hf = p[..., hf].sum(-1)
        if ratio_mode == "HF/(HF+LF)":
            er[:, c0:c0 + chunk] = e_hf / np.maximum(e_hf + e_lf, 1e-30)
        else:
            er[:, c0:c0 + chunk] = e_hf / np.maximum(e_lf, 1e-30)
        if progress:
            progress(int(100 * min(n_win, c0 + chunk) / n_win), "Calcul de l'Energy Ratio…")
    starts = np.arange(n_win) * step
    return (starts + win / 2.0) / fs, er


# ----------------------------------------------------------------------------- Page-Hinkley
def page_hinkley(er, bias=0.5, threshold=15.0):
    """er: (n_ch, n_t). Retourne (idx_nd (n_ch, -1 si aucune détection), un (n_ch, n_t) float32)."""
    er = np.asarray(er, dtype=np.float64)
    k = np.arange(1, er.shape[1] + 1)
    u = np.cumsum(er - np.cumsum(er, axis=1) / k - bias, axis=1)
    u_min = np.minimum.accumulate(np.minimum(u, 0.0), axis=1)
    un = u - u_min
    alarm = un > threshold
    has = alarm.any(axis=1)
    idx_na = np.where(has, alarm.argmax(axis=1), -1)
    masked = np.where(np.arange(er.shape[1])[None, :] <= idx_na[:, None], u, np.inf)
    idx_nd = np.where(has, masked.argmin(axis=1), -1)
    return idx_nd.astype(int), un.astype(np.float32)


# ----------------------------------------------------------------------------- EI
def compute_ei(times_er, er, nd_times, bad_mask, H_sec=5.0, decay_sec=1.0):
    """nd_times: (n_ch,) float avec NaN = pas de Nd. Retourne (ei_raw, ei_norm, n0)."""
    n_ch = er.shape[0]
    nd = np.asarray(nd_times, dtype=np.float64)
    valid = ~np.isnan(nd) & ~np.asarray(bad_mask, bool)
    if not valid.any():
        return np.zeros(n_ch), np.zeros(n_ch), None
    n0 = float(nd[valid].min())
    ei = np.zeros(n_ch)
    for i in np.where(valid)[0]:
        i0 = np.searchsorted(times_er, nd[i], "left")
        i1 = np.searchsorted(times_er, nd[i] + H_sec, "right")
        if i1 > i0:
            ei[i] = float(er[i, i0:i1].sum()) / (nd[i] - n0 + decay_sec)
    mx = ei.max()
    return ei, (ei / mx if mx > 0 else np.zeros(n_ch)), n0


# ----------------------------------------------------------------------------- affichage
def peak_envelope(Y, max_bins):
    """Décimation min/max sans aliasing. Y: (r, n). Retourne (pos_echantillons, Yenv)."""
    r, n = Y.shape
    if n <= 2 * max_bins:
        return np.arange(n, dtype=np.float64), Y
    edges = np.linspace(0, n, max_bins + 1).astype(np.int64)
    edges = np.unique(edges)
    mn = np.minimum.reduceat(Y, edges[:-1], axis=1)
    mx = np.maximum.reduceat(Y, edges[:-1], axis=1)
    out = np.empty((r, 2 * mn.shape[1]), Y.dtype)
    out[:, 0::2] = mn
    out[:, 1::2] = mx
    centers = (edges[:-1] + edges[1:]) / 2.0
    return np.repeat(centers, 2), out


def spectrogram_db(x, fs, fmax=120.0):
    nper = int(min(len(x), max(32, round(fs / 2))))
    nover = int(nper * 0.9)
    f, t, S = spectrogram(x.astype(np.float64), fs=fs, nperseg=nper, noverlap=nover, detrend="constant", mode="psd")
    keep = f <= min(fmax, fs / 2)
    return t, f[keep], 10.0 * np.log10(S[keep] + 1e-12)
