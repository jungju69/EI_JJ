"""Lecture EDF paresseuse (fenêtres à la demande), détection des canaux SEEG, montages."""
from __future__ import annotations

import re
import threading
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

import numpy as np
import pyedflib

# Plot : 1 à 3 lettres + prime optionnel + 1-2 chiffres (A1, A'4, TP12, HIP3, "SEEG A'04-Ref"…)
TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,3}['’ʼ′]?)0*(\d{1,2})(?![0-9])")
SHAFT_NAME_RE = re.compile(r"^([A-Za-z]{1,3}'?)(\d{1,2})$")

NON_SEEG = {"ECG", "EKG", "EMG", "EOG", "RES", "RESP", "TRI", "TRIG", "DC", "STI", "SPO", "PUL", "HR", "MAR", "EVE"}
SCALP_NAMES = {"FP1", "FP2", "F3", "F4", "F7", "F8", "FZ", "T3", "T4", "T5", "T6", "T7", "T8",
               "P3", "P4", "P7", "P8", "PZ", "C3", "C4", "CZ", "O1", "O2", "M1", "M2"}
SCALP_SENTINELS = {"FP1", "FP2", "FZ", "CZ", "PZ"}
UNIT_TO_UV = {"uv": 1.0, "µv": 1.0, "μv": 1.0, "mv": 1e3, "v": 1e6, "nv": 1e-3}


def _norm_prime(s: str) -> str:
    return s.replace("’", "'").replace("ʼ", "'").replace("′", "'")


def parse_label(raw: str):
    """Retourne (nom, shaft, contact) ou None. 'SEEG A'04-Ref' -> ("A'4", "A'", 4)."""
    for m in TOKEN_RE.finditer(raw.strip()):
        shaft = _norm_prime(m.group(1))
        if shaft.rstrip("'").upper() in NON_SEEG:
            continue
        n = int(m.group(2))
        return f"{shaft}{n}", shaft, n
    return None


def parse_contact_name(name: str):
    """Nom nettoyé ('A\'4') -> (shaft, contact) ; None si ce n'est pas un contact."""
    m = SHAFT_NAME_RE.match(name.strip())
    return (m.group(1), int(m.group(2))) if m else None


@dataclass
class ChannelInfo:
    index: int
    raw: str
    name: str
    shaft: str | None
    contact: int | None
    fs: float
    n_samples: int
    scale: float = 1.0
    suggested: bool = False
    note: str = ""


@dataclass(frozen=True)
class Derivation:
    name: str
    ia: int            # index EDF du contact actif
    ib: int = -1       # index EDF de la référence (-1 = monopolaire)
    parts: tuple = ()  # noms des contacts impliqués


def classify_channels(labels, fs_list, ns_list, dims):
    infos = []
    for i, raw in enumerate(labels):
        p = parse_label(raw)
        scale = UNIT_TO_UV.get(str(dims[i]).strip().lower(), 1.0)
        if p:
            infos.append(ChannelInfo(i, raw, p[0], p[1], p[2], float(fs_list[i]), int(ns_list[i]), scale))
        else:
            infos.append(ChannelInfo(i, raw, raw.strip(), None, None, float(fs_list[i]), int(ns_list[i]), scale,
                                     False, "non reconnu"))

    # Scalp EEG évident ? -> on n'exclut les noms 10-20 que dans ce cas
    tokens = {c.name.upper() for c in infos if c.shaft}
    scalp_present = len(tokens & SCALP_SENTINELS) >= 3
    groups = {}
    for c in infos:
        if c.shaft:
            groups.setdefault(c.shaft, []).append(c)

    seen = set()
    for c in infos:
        if not c.shaft:
            continue
        if scalp_present and c.name.upper() in SCALP_NAMES:
            c.note = "EEG scalp"
        elif c.name in seen:
            c.note = "doublon"
        elif len(groups[c.shaft]) < 3:
            c.note = "électrode <3 contacts (à vérifier)"
        else:
            c.suggested = True
        seen.add(c.name)

    # Fréquence majoritaire parmi les canaux suggérés
    sug = [c for c in infos if c.suggested]
    if sug:
        fs_ref = Counter(round(c.fs, 3) for c in sug).most_common(1)[0][0]
        for c in sug:
            if abs(c.fs - fs_ref) > 1e-3:
                c.suggested, c.note = False, f"fs {c.fs:g} Hz ≠ {fs_ref:g} Hz"
    return infos


class EdfSource:
    """Accès paresseux à un EDF : jamais le fichier complet en mémoire."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._f = pyedflib.EdfReader(path)
        labels = self._f.getSignalLabels()
        n = len(labels)
        fs = [self._f.getSampleFrequency(i) for i in range(n)]
        ns = [int(x) for x in self._f.getNSamples()]
        dims = [self._f.getPhysicalDimension(i) for i in range(n)]
        self.channels = classify_channels(labels, fs, ns, dims)
        self.n_total = n
        self.selected: list[ChannelInfo] = []
        self.sfreq = 0.0
        self.n_samples = 0
        self._cache = OrderedDict()
        try:
            on, du, tx = self._f.readAnnotations()
            self.annotations = sorted(
                [(float(o), float(d), str(t)) for o, d, t in zip(on, du, tx)], key=lambda a: a[0])
        except Exception:
            self.annotations = []

    # ------------------------------------------------------------------ sélection
    def set_selection(self, infos):
        if not infos:
            raise ValueError("Aucun canal sélectionné.")
        fss = {round(c.fs, 3) for c in infos}
        if len(fss) > 1:
            raise ValueError("Les canaux sélectionnés n'ont pas tous la même fréquence d'échantillonnage.")
        names = [c.name for c in infos]
        if len(set(names)) != len(names):
            raise ValueError("Deux canaux sélectionnés portent le même nom nettoyé.")
        self.selected = list(infos)
        self.sfreq = infos[0].fs
        self.n_samples = min(c.n_samples for c in infos)
        self._cache.clear()

    @property
    def duration(self):
        return self.n_samples / self.sfreq if self.sfreq else 0.0

    # ------------------------------------------------------------------ montages
    def derivations(self, bipolar: bool):
        if not bipolar:
            return [Derivation(c.name, c.index, -1, (c.name,)) for c in self.selected]
        shafts = {}
        for c in self.selected:
            if c.shaft:
                shafts.setdefault(c.shaft, []).append(c)
        out = []
        for shaft in sorted(shafts):
            cs = sorted(shafts[shaft], key=lambda c: c.contact)
            for a, b in zip(cs[:-1], cs[1:]):
                if b.contact == a.contact + 1:
                    out.append(Derivation(f"{a.name}-{b.name}", a.index, b.index, (a.name, b.name)))
        if not out:
            raise ValueError("Aucune paire bipolaire adjacente parmi les canaux sélectionnés.")
        return out

    # ------------------------------------------------------------------ lecture
    def _read(self, idx, start=0, n=None):
        ch = next(c for c in self.channels if c.index == idx)
        with self._lock:
            x = self._f.readSignal(idx, start, n) if n is not None else self._f.readSignal(idx, start)
        return (np.asarray(x) * ch.scale).astype(np.float32)

    def read_block(self, derivs, t0, t1):
        """(n_deriv, n) float32 en µV pour [t0, t1[ (secondes) ; lit chaque canal brut une seule fois."""
        s = max(0, int(round(t0 * self.sfreq)))
        e = min(self.n_samples, int(round(t1 * self.sfreq)))
        n = max(0, e - s)
        raw = {}
        for d in derivs:
            for i in (d.ia, d.ib):
                if i >= 0 and i not in raw:
                    raw[i] = self._read(i, s, n)[:n]
        out = np.empty((len(derivs), n), np.float32)
        for k, d in enumerate(derivs):
            out[k] = raw[d.ia] - raw[d.ib] if d.ib >= 0 else raw[d.ia]
        return out, s / self.sfreq

    def _read_full_cached(self, idx):
        if idx in self._cache:
            self._cache.move_to_end(idx)
            return self._cache[idx]
        x = self._read(idx, 0, self.n_samples)
        self._cache[idx] = x
        while len(self._cache) > 3:
            self._cache.popitem(last=False)
        return x

    def overview(self, derivs, n_bins=4000, progress=None, cancelled=None):
        """Enveloppe min/max par canal sur tout l'enregistrement (lecture en flux, RAM minimale)."""
        N = self.n_samples
        n_bins = int(min(n_bins, max(2, N // 4)))
        edges = np.linspace(0, N, n_bins + 1).astype(np.int64)
        edges = np.unique(edges)
        nb = len(edges) - 1
        mm = np.empty((len(derivs), nb, 2), np.float32)
        for k, d in enumerate(derivs):
            if cancelled and cancelled():
                raise InterruptedError
            x = self._read_full_cached(d.ia)
            if d.ib >= 0:
                x = x - self._read_full_cached(d.ib)
            mm[k, :, 0] = np.minimum.reduceat(x, edges[:-1])
            mm[k, :, 1] = np.maximum.reduceat(x, edges[:-1])
            if progress:
                progress(int(100 * (k + 1) / len(derivs)), f"Aperçu global {k + 1}/{len(derivs)}")
        centers = (edges[:-1] + edges[1:]) / 2.0 / self.sfreq
        self._cache.clear()
        return centers, mm

    def close(self):
        try:
            self._f.close()
        except Exception:
            pass
