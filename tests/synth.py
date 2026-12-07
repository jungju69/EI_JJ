"""Génère un EDF SEEG synthétique : bruit 1/f + crise (activité rapide) sur A1-A4 puis B1-B2."""
import numpy as np, pyedflib

def make_edf(path, fs=512, dur=120.0, onset=60.0, seed=0):
    rng = np.random.default_rng(seed)
    n = int(fs * dur)
    t = np.arange(n) / fs
    names = [f"A{i}" for i in range(1, 9)] + [f"B{i}" for i in range(1, 7)] + ["TP1", "TP2", "TP3", "TP4", "ECG1"]
    sig = []
    for k, nm in enumerate(names):
        w = rng.standard_normal(n)
        pink = np.cumsum(w) * 0.15; pink -= np.convolve(pink, np.ones(fs) / fs, "same")
        x = 20 * pink + 5 * rng.standard_normal(n) + 30 * np.sin(2 * np.pi * 6 * t + k)
        x += 8 * np.sin(2 * np.pi * 50 * t)                        # secteur
        if nm in ("A1", "A2", "A3", "A4"):                          # foyer précoce
            g = (t > onset + 0.5 * (int(nm[1]) - 1)) & (t < onset + 40)
            x += g * 60 * np.sin(2 * np.pi * 45 * t + rng.uniform(0, 6.28)) * rng.uniform(0.8, 1.2)
        if nm in ("B1", "B2", "B3"):                                # propagation tardive
            g = (t > onset + 12) & (t < onset + 40)
            x += g * 35 * np.sin(2 * np.pi * 38 * t + rng.uniform(0, 6.28))
        sig.append(x)
    labels = [f"SEEG {nm.replace('A','A').replace('B',chr(66))}-Ref" if not nm.startswith(("TP", "ECG")) else nm for nm in names]
    f = pyedflib.EdfWriter(path, len(names), file_type=pyedflib.FILETYPE_EDFPLUS)
    f.setHeader({"technician": "", "recording_additional": "", "patientname": "ANON", "patient_additional": "",
                 "patientcode": "", "equipment": "", "admincode": "", "sex": "", "startdate": __import__("datetime").datetime(2026, 1, 1), "birthdate": "", "gender": ""})
    f.setSignalHeaders([{"label": lb, "dimension": "uV", "sample_frequency": fs, "physical_min": -2000, "physical_max": 2000,
                         "digital_min": -32768, "digital_max": 32767, "transducer": "", "prefilter": ""} for lb in labels])
    f.writeSamples([np.asarray(s, dtype=np.float64) for s in sig])
    f.writeAnnotation(onset, -1, "Seizure onset")
    f.close()
    return names
