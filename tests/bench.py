"""Benchmark : EDF 90 canaux x 8 min @ 1024 Hz."""
import os, sys, time, tempfile, resource
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import numpy as np, pyedflib
from ei_studio.edf_io import EdfSource
from ei_studio import dsp

fs, dur, n_sh, n_c = 1024, 480, 9, 10
names = [f"{chr(65+s)}{c}" for s in range(n_sh) for c in range(1, n_c + 1)]
p = os.path.join(tempfile.mkdtemp(), "big.edf")
rng = np.random.default_rng(0)
f = pyedflib.EdfWriter(p, len(names), file_type=pyedflib.FILETYPE_EDFPLUS)
f.setSignalHeaders([{"label": n, "dimension": "uV", "sample_frequency": fs, "physical_min": -3000, "physical_max": 3000,
                     "digital_min": -32768, "digital_max": 32767, "transducer": "", "prefilter": ""} for n in names])
for k in range(dur):                                           # écriture par blocs d'1 s
    f.writeSamples([20 * rng.standard_normal(fs) for _ in names])
f.close()
print(f"EDF : {os.path.getsize(p)/1e6:.0f} Mo, {len(names)} canaux, {dur}s @ {fs} Hz")
t = time.time(); src = EdfSource(p); src.set_selection([c for c in src.channels if c.suggested]); print(f"ouverture + classification : {time.time()-t:.2f} s")
der = src.derivations(True)
t = time.time(); ov = src.overview(der); print(f"aperçu global ({len(der)} dériv., min/max) : {time.time()-t:.1f} s")
t = time.time(); blk, _ = src.read_block(der[:30], 100, 130); print(f"lecture fenêtre 30 s x 30 dériv. : {1000*(time.time()-t):.0f} ms")
t = time.time(); data, _ = src.read_block(der, 100, 220); print(f"lecture fenêtre analyse 120 s x {len(der)} dériv. : {time.time()-t:.2f} s")
t = time.time(); data = dsp.notch_filter(data, fs, 50.0); print(f"notch 50 Hz + harmoniques : {time.time()-t:.2f} s")
t = time.time(); te, er = dsp.compute_er(data, fs, fs, fs // 4, (3.5, 12.4), (12.4, 97), "HF/LF"); t_er = time.time() - t
t = time.time(); idx, un = dsp.page_hinkley(er); t_ph = time.time() - t
print(f"ER ({er.shape[1]} fenêtres) : {t_er:.2f} s · Page-Hinkley : {1000*t_ph:.0f} ms")
t = time.time(); pos, Y = dsp.peak_envelope(data[:40], 1500); print(f"décimation d'affichage 40 canaux : {1000*(time.time()-t):.0f} ms")
print(f"pic mémoire process : {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.0f} Mo")
