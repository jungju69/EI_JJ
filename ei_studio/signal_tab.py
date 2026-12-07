"""Onglet 1 — navigation dans la SEEG, sélection de la fenêtre [t0, t1] et des canaux BAD.

Performance : seuls les ~30 canaux visibles sont dessinés ; en vue large on affiche une enveloppe
min/max pré-calculée (aucun aliasing), en zoom on lit la fenêtre dans l'EDF à la demande.
"""
import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton,
                             QScrollBar, QVBoxLayout, QWidget)

from .dsp import peak_envelope
from .theme import style_plot
from .traces import TraceLayer
from .widgets import GainAxis, TimeScroll, time_row


class SignalTab(QWidget):
    montageChanged = pyqtSignal(bool)
    analyseRequested = pyqtSignal(float, float)
    LOD_SPAN = 90.0       # au-delà : enveloppe globale ; en-deçà : lecture EDF de la fenêtre

    def __init__(self, theme):
        super().__init__()
        self.theme = theme
        self.src = None
        self.derivs = []
        self.names = []
        self.bads = set()
        self.ov_t = self.ov_mm = None
        self.gain = 1.0
        self.scale = 100.0
        self.n_show = 30
        self._win = None
        self._guard = False
        self._ann_items = []
        self.gains = {}          # gain individuel par dérivation (nom -> facteur)
        self.sel_row = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)

        # --- barre 1 : affichage
        r1 = QHBoxLayout()
        self.btn_gp = QPushButton("Gain +"); self.btn_gm = QPushButton("Gain −")
        self.btn_reset = QPushButton("Zoom 30 s")
        self.btn_bad = QPushButton("Marquer BAD (clic signal)"); self.btn_bad.setCheckable(True); self.btn_bad.setObjectName("danger")
        self.chk_bip = QCheckBox("Montage bipolaire"); self.chk_bip.setChecked(True)
        self.chk_notch = QCheckBox("Notch"); self.chk_notch.setChecked(True)
        self.cb_hz = QComboBox(); self.cb_hz.addItems(["50 Hz", "60 Hz"])
        self.cb_ann = QComboBox(); self.cb_ann.setMinimumWidth(220); self.cb_ann.setToolTip("Aller à une annotation de l'EDF")
        for w in (self.btn_gp, self.btn_gm, self.btn_reset, self.btn_bad, self.chk_bip, self.chk_notch, self.cb_hz):
            r1.addWidget(w)
        r1.addStretch(1)
        r1.addWidget(QLabel("Annotations :")); r1.addWidget(self.cb_ann)
        lay.addLayout(r1)

        rg = QHBoxLayout()
        self.lbl_sel = QLabel("Canal sélectionné : — (clic sur un tracé · molette sur un label = gain de ce canal)")
        self.btn_cm = QPushButton("−"); self.btn_cp = QPushButton("+"); self.btn_cr = QPushButton("1×")
        self.btn_gr = QPushButton("Réinit. tous les gains")
        for b in (self.btn_cm, self.btn_cp, self.btn_cr):
            b.setFixedWidth(40); b.setToolTip("Gain du canal sélectionné")
        rg.addWidget(self.lbl_sel); rg.addWidget(self.btn_cm); rg.addWidget(self.btn_cp); rg.addWidget(self.btn_cr)
        rg.addStretch(1); rg.addWidget(self.btn_gr)
        lay.addLayout(rg)

        # --- barre 2 : fenêtre d'analyse
        r2 = QHBoxLayout()
        self.sp_t0 = QDoubleSpinBox(); self.sp_t1 = QDoubleSpinBox()
        for s in (self.sp_t0, self.sp_t1):
            s.setDecimals(2); s.setRange(0, 1e7); s.setSuffix(" s"); s.setSingleStep(1.0)
        r2.addWidget(QLabel("Fenêtre d'analyse :")); r2.addWidget(self.sp_t0)
        r2.addWidget(QLabel("→")); r2.addWidget(self.sp_t1)
        self.lbl_info = QLabel(""); self.lbl_info.setObjectName("muted")
        r2.addWidget(self.lbl_info, 1)
        self.btn_go = QPushButton("Analyser cette fenêtre  ▶"); self.btn_go.setObjectName("primary")
        self.btn_go.setEnabled(False)
        r2.addWidget(self.btn_go)
        lay.addLayout(r2)

        # --- tracé
        row = QHBoxLayout()
        self.pw = pg.PlotWidget(axisItems={"left": GainAxis(self._wheel_gain)})
        self.pw.getViewBox().invertY(True)
        self.pw.setMouseEnabled(x=True, y=False)
        self.pw.showGrid(x=True, y=False, alpha=0.2)
        self.pw.setLabel("bottom", "Temps", units="s")
        self.pw.getAxis("left").setWidth(125)
        self.pw.hideButtons()
        self.vscroll = QScrollBar(Qt.Orientation.Vertical)
        row.addWidget(self.pw, 1); row.addWidget(self.vscroll)
        lay.addLayout(row, 1)
        self.tscroll = TimeScroll(self.pw)
        lay.addWidget(time_row(self.tscroll, 125, self.vscroll.sizeHint().width()))

        self.sel_band = pg.LinearRegionItem(values=(0, 1), orientation="horizontal", movable=False)
        for ln in self.sel_band.lines:
            ln.setPen(pg.mkPen(None))
        self.sel_band.setZValue(1); self.sel_band.hide()
        self.pw.addItem(self.sel_band)
        self.layer = TraceLayer(self.pw)
        self.region = pg.LinearRegionItem(values=(0, 60))
        self.region.setZValue(5)
        self.pw.addItem(self.region)

        self._timer = QTimer(self); self._timer.setSingleShot(True); self._timer.setInterval(25)
        self._timer.timeout.connect(self._render)

        self.btn_gp.clicked.connect(lambda: self._set_gain(1.3))
        self.btn_gm.clicked.connect(lambda: self._set_gain(1 / 1.3))
        self.btn_cp.clicked.connect(lambda: self._chan_gain(1.2))
        self.btn_cm.clicked.connect(lambda: self._chan_gain(1 / 1.2))
        self.btn_cr.clicked.connect(lambda: self._chan_gain(None))
        self.btn_gr.clicked.connect(self._reset_gains)
        self.btn_reset.clicked.connect(self._reset_zoom)
        self.btn_bad.toggled.connect(lambda on: self.pw.setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.ArrowCursor))
        self.chk_bip.toggled.connect(self.montageChanged)
        self.cb_ann.activated.connect(self._goto_annotation)
        self.vscroll.valueChanged.connect(self._on_vscroll)
        self.pw.getViewBox().sigRangeChanged.connect(lambda *_: self._timer.start())
        self.pw.scene().sigMouseClicked.connect(self._on_click)
        self.region.sigRegionChanged.connect(self._on_region)
        self.sp_t0.valueChanged.connect(self._on_spin)
        self.sp_t1.valueChanged.connect(self._on_spin)
        self.btn_go.clicked.connect(lambda: self.analyseRequested.emit(self.sp_t0.value(), self.sp_t1.value()))
        self.restyle()

    # ------------------------------------------------------------------ données
    def set_data(self, src, derivs, ov_t, ov_mm, bads=None, window=None):
        self.src, self.derivs = src, derivs
        self.names = [d.name for d in derivs]
        self.ov_t, self.ov_mm = ov_t, ov_mm
        if bads is not None:
            self.bads = set(bads)
        self._win = None
        dur = src.duration
        self.scale = float(np.percentile(np.abs(ov_mm), 98)) or 100.0
        self.n_show = min(30, len(derivs))
        self.vscroll.setRange(0, max(0, len(derivs) - self.n_show))
        self.vscroll.setPageStep(self.n_show)
        self.vscroll.setValue(0)
        self.pw.setLimits(xMin=0, xMax=dur, minXRange=0.5, maxXRange=dur)
        self.tscroll.set_limits(0, dur)
        self.sel_row = None; self.sel_band.hide()
        self._guard = True
        self.sp_t0.setMaximum(dur); self.sp_t1.setMaximum(dur)
        t0, t1 = window if window else (0.0, min(60.0, dur))
        self.sp_t0.setValue(t0); self.sp_t1.setValue(t1)
        self.region.setBounds((0, dur))
        self.region.setRegion((t0, t1))
        self._guard = False

        self.cb_ann.blockSignals(True)
        self.cb_ann.clear()
        self.cb_ann.addItem("— aucune —")
        for on, du, tx in src.annotations:
            self.cb_ann.addItem(f"{on:9.1f} s  {tx[:40]}", on)
        self.cb_ann.blockSignals(False)
        self._draw_annotations()

        self._update_ticks()
        self._reset_zoom()
        self._update_info()
        self._render()
        self.btn_go.setEnabled(True)

    def _draw_annotations(self):
        for it in self._ann_items:
            self.pw.removeItem(it)
        self._ann_items = []
        anns = self.src.annotations
        if not anns or len(anns) > 300:
            return
        pal = self.theme.pal
        for on, du, tx in anns:
            ln = pg.InfiniteLine(pos=on, angle=90, pen=pg.mkPen(pal["warn"], width=1, style=Qt.PenStyle.DotLine))
            ln.setZValue(4)
            self.pw.addItem(ln)
            self._ann_items.append(ln)

    # ------------------------------------------------------------------ affichage
    def _is_bad(self, d):
        return d.name in self.bads or any(p in self.bads for p in d.parts)

    def _update_ticks(self):
        ticks = [(i, self._tick_label(d)) for i, d in enumerate(self.derivs)]
        self.pw.getAxis("left").setTicks([ticks])

    def _tick_label(self, d):
        g = self.gains.get(d.name, 1.0)
        txt = f"[BAD] {d.name}" if self._is_bad(d) else d.name
        return txt + (f" ×{g:.1f}" if abs(g - 1.0) > 0.02 else "")

    def _select(self, row):
        self.sel_row = row
        if row is None or not (0 <= row < len(self.derivs)):
            self.sel_row = None; self.sel_band.hide()
            self.lbl_sel.setText("Canal sélectionné : — (clic sur un tracé · molette sur un label = gain de ce canal)")
            return
        d = self.derivs[row]
        self.sel_band.setRegion((row - 0.5, row + 0.5)); self.sel_band.show()
        self.lbl_sel.setText(f"Canal sélectionné : {d.name}  (gain ×{self.gains.get(d.name, 1.0):.2f})")

    def _chan_gain(self, factor, row=None):
        row = self.sel_row if row is None else row
        if row is None:
            return
        name = self.derivs[row].name
        g = 1.0 if factor is None else min(50.0, max(0.02, self.gains.get(name, 1.0) * factor))
        if abs(g - 1.0) < 1e-6:
            self.gains.pop(name, None)
        else:
            self.gains[name] = g
        self._select(row); self._update_ticks(); self._render()

    def _wheel_gain(self, row, delta):
        if 0 <= row < len(self.derivs):
            self._chan_gain(1.15 if delta > 0 else 1 / 1.15, row)

    def _reset_gains(self):
        self.gains.clear(); self._select(self.sel_row); self._update_ticks(); self._render()

    def _set_gain(self, f):
        self.gain *= f
        self._render()

    def _reset_zoom(self):
        if self.src is None:
            return
        self.pw.setXRange(0, min(30.0, self.src.duration), padding=0)
        self._on_vscroll(self.vscroll.value())

    def _on_vscroll(self, v):
        self.pw.setYRange(v - 0.5, v + self.n_show - 0.5, padding=0)

    def _render(self):
        if self.src is None:
            return
        (x0, x1), (y0, y1) = self.pw.getViewBox().viewRange()
        n = len(self.derivs)
        r0 = max(0, int(np.floor(min(y0, y1) + 0.5)))
        r1 = min(n, int(np.ceil(max(y0, y1) - 0.5)) + 1)
        if r1 <= r0:
            return
        rows = np.arange(r0, r1)
        fs = self.src.sfreq
        span = x1 - x0
        max_bins = max(400, int(self.pw.width()))
        if span <= self.LOD_SPAN:
            c = self._win
            if not (c and c["ta"] <= x0 and c["tb"] >= x1 and c["r0"] <= r0 and c["r1"] >= r1):
                ta, tb = max(0.0, x0 - span * 0.5), min(self.src.duration, x1 + span * 0.5)
                data, t_start = self.src.read_block(self.derivs[r0:r1], ta, tb)
                c = self._win = dict(ta=ta, tb=tb, r0=r0, r1=r1, data=data, t0=t_start)
            i0 = max(0, int((x0 - c["t0"]) * fs) - 1)
            i1 = min(c["data"].shape[1], int((x1 - c["t0"]) * fs) + 2)
            sub = c["data"][r0 - c["r0"]:r1 - c["r0"], i0:i1]
            if sub.shape[1] < 2:
                return
            pos, Y = peak_envelope(sub, max_bins)
            t = c["t0"] + (i0 + pos) / fs
        else:
            ot = self.ov_t
            i0 = max(0, int(np.searchsorted(ot, x0)) - 1)
            i1 = min(len(ot), int(np.searchsorted(ot, x1)) + 1)
            mm = self.ov_mm[r0:r1, i0:i1]
            Y = np.empty((r1 - r0, 2 * mm.shape[1]), np.float32)
            Y[:, 0::2] = mm[..., 0]; Y[:, 1::2] = mm[..., 1]
            t = np.repeat(ot[i0:i1], 2)
        g = np.array([self.gains.get(self.derivs[r].name, 1.0) for r in rows])[:, None]
        Y = Y / self.scale * 0.45 * self.gain * g + rows[:, None]
        bad = [self._is_bad(self.derivs[r]) for r in rows]
        self.layer.set_data(t, Y, rows, bad)

    # ------------------------------------------------------------------ interactions
    def _on_click(self, ev):
        if self.src is None or ev.button() != Qt.MouseButton.LeftButton:
            return
        vb = self.pw.getViewBox()
        in_label = self.pw.getAxis("left").sceneBoundingRect().contains(ev.scenePos())
        in_plot = vb.sceneBoundingRect().contains(ev.scenePos())
        if not (in_label or in_plot):
            return
        r = int(round(vb.mapSceneToView(ev.scenePos()).y()))
        if in_plot and not self.btn_bad.isChecked():
            self._select(r if 0 <= r < len(self.derivs) else None)
            return
        if 0 <= r < len(self.derivs):
            name = self.derivs[r].name
            self.bads.symmetric_difference_update({name})
            self._update_ticks(); self._render(); self._update_info()

    def _on_region(self):
        if self._guard:
            return
        a, b = self.region.getRegion()
        self._guard = True
        self.sp_t0.setValue(a); self.sp_t1.setValue(b)
        self._guard = False
        self._update_info()

    def _on_spin(self):
        if self._guard:
            return
        a, b = self.sp_t0.value(), self.sp_t1.value()
        if b > a:
            self._guard = True
            self.region.setRegion((a, b))
            self._guard = False
            self._update_info()

    def _goto_annotation(self, idx):
        if idx <= 0 or self.src is None:
            return
        t = float(self.cb_ann.itemData(idx))
        dur = self.src.duration
        self.pw.setXRange(max(0, t - 30), min(dur, t + 60), padding=0)
        a, b = max(0.0, t - 30), min(dur, t + 60)   # suggestion : ≥ 30 s de base avant l'onset
        self.sp_t0.setValue(a); self.sp_t1.setValue(b)

    def _update_info(self):
        a, b = self.sp_t0.value(), self.sp_t1.value()
        self.lbl_info.setText(f"  durée {b - a:.1f} s   |   canaux BAD : {len(self.bads)}")

    # ------------------------------------------------------------------ état / thème
    def notch_params(self):
        return self.chk_notch.isChecked(), 50.0 if self.cb_hz.currentIndex() == 0 else 60.0

    def get_state(self):
        on, hz = self.notch_params()
        return dict(window=[self.sp_t0.value(), self.sp_t1.value()], bads=sorted(self.bads), gains=dict(self.gains),
                    bipolar=self.chk_bip.isChecked(), notch=on, notch_hz=hz)

    def apply_ui_state(self, st):
        self.chk_bip.blockSignals(True); self.chk_bip.setChecked(st.get("bipolar", True)); self.chk_bip.blockSignals(False)
        self.gains = dict(st.get("gains", {}))
        self.chk_notch.setChecked(st.get("notch", True))
        self.cb_hz.setCurrentIndex(0 if st.get("notch_hz", 50.0) == 50.0 else 1)

    def restyle(self):
        p = self.theme.pal
        style_plot(self.pw, p)
        self.layer.restyle(p["trace"], p["trace_bad"])
        self.sel_band.setBrush(pg.mkBrush(*p["sel"]))
        self.region.setBrush(pg.mkBrush(*p["region"]))
        for ln in self.region.lines:
            ln.setPen(pg.mkPen(p["region_pen"], width=2))
        for it in self._ann_items:
            it.setPen(pg.mkPen(p["warn"], width=1, style=Qt.PenStyle.DotLine))
