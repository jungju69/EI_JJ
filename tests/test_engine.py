"""pytest — non-régression vs script d'origine + parsing EDF."""
import os, sys, tempfile
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
sys.path.insert(0, os.path.dirname(__file__))
from ei_studio import dsp
from ei_studio.edf_io import EdfSource, parse_label
import legacy_reference as ref
from synth import make_edf


def test_parse_label():
    assert parse_label("SEEG A'04-Ref")[0] == "A'4"
    assert parse_label("POL B1")[0] == "B1"
    assert parse_label("EEG TP12-Ref")[0] == "TP12"
    assert parse_label("HIP3")[0] == "HIP3"
    assert parse_label("ECG1") is None and parse_label("EMG2") is None


def test_er_ph_ei_match_legacy():
    rng = np.random.default_rng(1)
    fs = 256; x = rng.standard_normal((6, fs * 40)); x[:3, fs * 25:] += 4 * np.sin(2 * np.pi * 40 * np.arange(fs * 15) / fs)
    for mode in ("HF/LF", "HF/(HF+LF)"):
        t0, e0 = ref.compute_er_series(x, fs, fs, fs // 4, (3.5, 12.4), (12.4, 97.0), mode)
        t1, e1 = dsp.compute_er(x, fs, fs, fs // 4, (3.5, 12.4), (12.4, 97.0), mode)
        assert np.allclose(t0, t1) and np.allclose(e0, e1, rtol=2e-3, atol=1e-6)
    nd1, un1 = dsp.page_hinkley(e0, 0.5, 15.0)
    for i in range(6):
        nd0, un0 = ref.page_hinkley_detect(e0[i], 0.5, 15.0)
        assert (nd0 if nd0 is not None else -1) == nd1[i] and np.allclose(un0, un1[i], atol=1e-4)
    t0_, e_, _ = None, e0, None
    nd_t = [float(t1[j]) if j >= 0 else np.nan for j in nd1]
    bad = np.zeros(6, bool); bad[5] = True
    a = ref.compute_ei_from_onsets(t1, e0, nd_t, bad); b = dsp.compute_ei(t1, e0, nd_t, bad)
    assert np.allclose(a[1], b[1], atol=1e-5) and a[2] == b[2]


def test_edf_pipeline():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "s.edf"); make_edf(p)
        src = EdfSource(p)
        sel = [c for c in src.channels if c.suggested]
        assert {c.name for c in sel} >= {"A1", "B1", "TP1"} and not any(c.raw == "ECG1" for c in sel)
        src.set_selection(sel)
        der = src.derivations(True)
        assert any(x.name == "A1-A2" for x in der)
        blk, t0 = src.read_block(der[:3], 10, 20)
        assert blk.shape == (3, 10 * 512)
        c, mm = src.overview(der)
        assert mm.shape[0] == len(der) and src.annotations and abs(src.annotations[0][0] - 60) < 1e-6
        src.close()
