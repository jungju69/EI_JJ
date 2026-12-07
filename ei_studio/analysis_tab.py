"""Onglet 2 — Energy Ratio, détection Page-Hinkley, édition des Nd, inspecteur spectrogramme/ER."""
import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QGroupBox,
                             QHBoxLayout, QLabel, QMessageBox, QPushButton, QRadioButton, QScrollArea,
                             QScrollBar, QSlider, QSpinBox, QSplitter, QVBoxLayout, QWidget)

from . import dsp
from .theme import style_plot
from .traces import TraceLayer
from .widgets import GainAxis, TimeScroll, time_row
from .workers import Worker


def _dspin(lo, hi, val, step=0.1, dec=2):
    s = QDoubleSpinBox(); s.setRange(lo, hi); s.setSingleStep(step); s.setDecimals(dec); s.setValue(val)
    return s


class AnalysisTab(QWidget):
    changed = pyqtSignal()            # EI recalculé (nouveaux Nd, bad…)
    progress = pyqtSignal(int, str)
    busy = pyqtSignal(bool)
    message = pyqtSignal(str)

    def __init__(self, theme):
        super().__init__()
        self.theme = theme
        self.data = None
        self.names = []
        self.fs = 0.0
        self.t_off = 0.0
        self.n_ch = 0
        self.times_er = self.er = self.un = None
        self.nd_auto = self.nd_manual = None
        self.nd_removed = self.bad_mask = None
        self.ei_norm = None
        self.n0 = None
        self.worker = None
        self._undo, self._redo = [], []
        self._pending = None
        self._inspect_idx = None
        self._vis = np.array([], int)
        self.gains = np.ones(0)
        self.computed = np.zeros(0, bool)
        self._computed_key = None      # paramètres utilisés au dernier « Calculer »
        self._applied = None           # idem, sous forme de dict (EI, rapport PDF)
        self._last_dirty = False

        root = QHBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        self._build_left(root)
        self._build_right(root)

        self._timer = QTimer(self); self._timer.setSingleShot(True); self._timer.setInterval(25)
        self._timer.timeout.connect(self._render_traces)
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo)
        QShortcut(QKeySequence("Ctrl+Y"), self, activated=self.redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, activated=self.redo)
        self.restyle()
        self._update_compute_state()

    # ================================================================== construction UI
    def _build_left(self, root):
        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 0, 0); ll.setSpacing(4)

        # barre d'outils au-dessus du tracé
        bar = QHBoxLayout()
        self.btn_spec = QPushButton("Spectrogramme / ER"); self.btn_spec.setCheckable(True)
        self.btn_spec.setToolTip("Afficher / masquer le panneau spectrogramme + courbe ER du canal sélectionné")
        self.lbl_sel = QLabel("Canal : — (clic en mode Inspecter · molette sur un label = gain)")
        self.btn_cm = QPushButton("−"); self.btn_cp = QPushButton("+"); self.btn_cr = QPushButton("1×")
        self.btn_gr = QPushButton("Réinit. gains")
        for b_ in (self.btn_cm, self.btn_cp, self.btn_cr):
            b_.setFixedWidth(40); b_.setToolTip("Gain du canal sélectionné")
        bar.addWidget(self.btn_spec); bar.addSpacing(14); bar.addWidget(self.lbl_sel)
        bar.addWidget(self.btn_cm); bar.addWidget(self.btn_cp); bar.addWidget(self.btn_cr)
        bar.addStretch(1); bar.addWidget(self.btn_gr)
        ll.addLayout(bar)

        self.split = QSplitter(Qt.Orientation.Vertical)
        top = QWidget(); tv = QVBoxLayout(top); tv.setContentsMargins(0, 0, 0, 0); tv.setSpacing(2)
        row = QHBoxLayout(); row.setContentsMargins(0, 0, 0, 0)
        self.pw = pg.PlotWidget(axisItems={"left": GainAxis(self._wheel_gain)})
        self.pw.getViewBox().invertY(True)
        self.pw.getViewBox().setMenuEnabled(False)
        self.pw.setMouseEnabled(x=True, y=False)
        self.pw.setLabel("bottom", "Temps", units="s")
        self.pw.getAxis("left").setWidth(112)
        self.pw.hideButtons()
        self.vscroll = QScrollBar(Qt.Orientation.Vertical)
        row.addWidget(self.pw, 1); row.addWidget(self.vscroll)
        tv.addLayout(row, 1)
        self.tscroll = TimeScroll(self.pw)
        tv.addWidget(time_row(self.tscroll, 112, self.vscroll.sizeHint().width()))
        self.split.addWidget(top)

        self.sel_band = pg.LinearRegionItem(values=(0, 1), orientation="horizontal", movable=False)
        for ln in self.sel_band.lines:
            ln.setPen(pg.mkPen(None))
        self.sel_band.setZValue(1); self.sel_band.hide(); self.pw.addItem(self.sel_band)
        self.img = pg.ImageItem(); self.img.setZValue(0)
        self.pw.addItem(self.img)
        self.layer = TraceLayer(self.pw, z=10)
        self.n0_line = pg.InfiniteLine(angle=90); self.n0_line.setZValue(15); self.pw.addItem(self.n0_line)
        self.n0_line.hide()
        self.sc_auto = pg.ScatterPlotItem(size=10, brush=pg.mkBrush(None)); self.sc_auto.setZValue(20)
        self.sc_man = pg.ScatterPlotItem(size=10, brush=pg.mkBrush(None)); self.sc_man.setZValue(21)
        self.pw.addItem(self.sc_auto); self.pw.addItem(self.sc_man)

        self.bottom = QWidget(); bl = QHBoxLayout(self.bottom); bl.setContentsMargins(0, 0, 0, 0)
        self.insp = pg.GraphicsLayoutWidget()
        self.p_spec = self.insp.addPlot(row=0, col=0)
        self.p_er = self.insp.addPlot(row=1, col=0)
        for p in (self.p_spec, self.p_er):
            p.getAxis("left").setWidth(112)
            p.setMouseEnabled(x=True, y=False)
            p.hideButtons()
            p.setXLink(self.pw.getViewBox())
        self.p_spec.setLabel("left", "Hz")
        self.p_spec.getAxis("bottom").setStyle(showValues=False)
        self.spec_img = pg.ImageItem(); self.p_spec.addItem(self.spec_img)
        spacer = QWidget(); spacer.setFixedWidth(self.vscroll.sizeHint().width())
        bl.addWidget(self.insp, 1); bl.addWidget(spacer)
        self.split.addWidget(self.bottom)
        self.bottom.hide()                       # masqué par défaut : plus de place pour le signal
        self.split.setSizes([620, 240])
        ll.addWidget(self.split, 1)
        root.addWidget(left, 1)

        self.vscroll.valueChanged.connect(self._apply_yrange)
        self.pw.getViewBox().sigRangeChanged.connect(lambda *_: self._timer.start())
        self.pw.scene().sigMouseClicked.connect(self._on_click)
        self.btn_spec.toggled.connect(self._toggle_inspector)
        self.btn_cp.clicked.connect(lambda: self._chan_gain(1.2))
        self.btn_cm.clicked.connect(lambda: self._chan_gain(1 / 1.2))
        self.btn_cr.clicked.connect(lambda: self._chan_gain(None))
        self.btn_gr.clicked.connect(self._reset_gains)

    def _build_right(self, root):
        panel = QWidget()
        v = QVBoxLayout(panel); v.setSpacing(8); v.setContentsMargins(2, 2, 6, 2)

        # --- Energy Ratio
        g = QGroupBox("Energy Ratio"); gl = QGridLayout(g)
        self.lbl_sr = QLabel("Fs : —"); self.lbl_res = QLabel("Résolution : —")
        gl.addWidget(self.lbl_sr, 0, 0, 1, 2); gl.addWidget(self.lbl_res, 0, 2, 1, 2)
        self.sp_win = QSpinBox(); self.sp_win.setRange(16, 65536)
        self.sp_step = QSpinBox(); self.sp_step.setRange(1, 32768)
        gl.addWidget(QLabel("Fenêtre [pts]"), 1, 0); gl.addWidget(self.sp_win, 1, 1)
        gl.addWidget(QLabel("Pas [pts]"), 1, 2); gl.addWidget(self.sp_step, 1, 3)
        self.sp_hf0 = _dspin(0.5, 500, 12.4); self.sp_hf1 = _dspin(1, 500, 97.0)
        self.sp_lf0 = _dspin(0.1, 500, 3.5); self.sp_lf1 = _dspin(0.5, 500, 12.4)
        gl.addWidget(QLabel("Min / Max"), 2, 1, 1, 2, alignment=Qt.AlignmentFlag.AlignCenter)
        gl.addWidget(QLabel("HF [Hz]"), 3, 0); gl.addWidget(self.sp_hf0, 3, 1); gl.addWidget(self.sp_hf1, 3, 2)
        gl.addWidget(QLabel("LF [Hz]"), 4, 0); gl.addWidget(self.sp_lf0, 4, 1); gl.addWidget(self.sp_lf1, 4, 2)
        self.rb_hflf = QRadioButton("HF/LF"); self.rb_hfn = QRadioButton("HF/(HF+LF)"); self.rb_hflf.setChecked(True)
        bg = QButtonGroup(self); bg.addButton(self.rb_hflf); bg.addButton(self.rb_hfn)
        gl.addWidget(self.rb_hflf, 5, 0, 1, 2); gl.addWidget(self.rb_hfn, 5, 2, 1, 2)
        v.addWidget(g)

        # --- Détection
        g = QGroupBox("Détection (Page-Hinkley)"); gl = QGridLayout(g)
        self.sp_bias = _dspin(0, 50, 0.5); self.sp_thr = _dspin(0.01, 1e6, 15.0, 1.0)
        self.sp_decay = _dspin(0.1, 20, 1.0); self.sp_eiwin = QSpinBox(); self.sp_eiwin.setRange(16, 1000000)
        gl.addWidget(QLabel("Bias (ν)"), 0, 0); gl.addWidget(self.sp_bias, 0, 1)
        gl.addWidget(QLabel("Seuil (λ)"), 0, 2); gl.addWidget(self.sp_thr, 0, 3)
        gl.addWidget(QLabel("Decay τ [s]"), 1, 0); gl.addWidget(self.sp_decay, 1, 1)
        gl.addWidget(QLabel("Fenêtre EI [pts]"), 1, 2); gl.addWidget(self.sp_eiwin, 1, 3)
        v.addWidget(g)

        # --- Calcul & édition
        g = QGroupBox("Calcul && édition"); gl = QGridLayout(g)
        self.btn_compute = QPushButton("Calculer"); self.btn_compute.setObjectName("primary")
        self.btn_compute.setToolTip("Recalcule ER + détection + EI avec les paramètres affichés (Nd manuels conservés).\n"
                                    "Grisé quand les résultats sont à jour ; actif dès qu'un paramètre est modifié.")
        self.btn_cancel = QPushButton("Annuler le calcul"); self.btn_cancel.setEnabled(False)
        gl.addWidget(self.btn_compute, 0, 0); gl.addWidget(self.btn_cancel, 0, 1)
        self.btn_edit = QPushButton("Éditer Nd"); self.btn_edit.setObjectName("warn")
        self.btn_badm = QPushButton("Marquer BAD"); self.btn_badm.setObjectName("danger")
        self.btn_insp = QPushButton("Inspecter")
        grp = QButtonGroup(self); grp.setExclusive(True)
        for b in (self.btn_edit, self.btn_badm, self.btn_insp):
            b.setCheckable(True); grp.addButton(b)
        self.btn_insp.setChecked(True)
        gl.addWidget(self.btn_edit, 1, 0); gl.addWidget(self.btn_badm, 1, 1); gl.addWidget(self.btn_insp, 2, 0, 1, 2)
        self.btn_undo = QPushButton("↶ Annuler"); self.btn_redo = QPushButton("↷ Rétablir")
        self.btn_rst_nd = QPushButton("Réinit. Nd manuels"); self.btn_rst_bad = QPushButton("Restaurer BAD")
        gl.addWidget(self.btn_undo, 3, 0); gl.addWidget(self.btn_redo, 3, 1)
        gl.addWidget(self.btn_rst_nd, 4, 0); gl.addWidget(self.btn_rst_bad, 4, 1)
        v.addWidget(g)

        g = QGroupBox("Résultats EI (en direct)"); gl = QVBoxLayout(g)
        self.pw_live = pg.PlotWidget(); self.pw_live.setFixedHeight(215)
        self.pw_live.getViewBox().invertY(True); self.pw_live.getViewBox().setMenuEnabled(False)
        self.pw_live.setMouseEnabled(x=False, y=False); self.pw_live.hideButtons()
        self.pw_live.getAxis("left").setWidth(72); self.pw_live.setLabel("bottom", "EI normalisé")
        gl.addWidget(self.pw_live)
        v.addWidget(g)

        # --- Affichage
        g = QGroupBox("Affichage"); gl = QGridLayout(g)
        self.chk_sig = QCheckBox("Signal"); self.chk_sig.setChecked(True)
        self.cb_map = QComboBox(); self.cb_map.addItems(["Energy Ratio", "UN (Page-Hinkley)", "Aucune carte"])
        self.chk_log = QCheckBox("ER en échelle log"); self.chk_log.setChecked(True)
        gl.addWidget(self.chk_sig, 0, 0); gl.addWidget(self.cb_map, 0, 1)
        gl.addWidget(self.chk_log, 1, 0, 1, 2)
        gp = QPushButton("+"); gm = QPushButton("−")
        gp.clicked.connect(lambda: self._amp(1.3)); gm.clicked.connect(lambda: self._amp(1 / 1.3))
        r = QHBoxLayout(); r.addWidget(QLabel("Gain signal")); r.addWidget(gm); r.addWidget(gp)
        gl.addLayout(r, 2, 0, 1, 2)
        self.sp_show = QSpinBox(); self.sp_show.setRange(5, 400); self.sp_show.setValue(40)
        gl.addWidget(QLabel("Canaux affichés"), 3, 0); gl.addWidget(self.sp_show, 3, 1)
        self.slider = QSlider(Qt.Orientation.Horizontal); self.slider.setRange(10, 300); self.slider.setValue(100)
        gl.addWidget(QLabel("Contraste carte"), 4, 0); gl.addWidget(self.slider, 4, 1)
        self.cb_cmap = QComboBox(); self.cb_cmap.addItems(["viridis", "plasma", "inferno", "magma", "cividis"])
        gl.addWidget(QLabel("Palette"), 5, 0); gl.addWidget(self.cb_cmap, 5, 1)
        self.btn_zoom = QPushButton("Réinitialiser le zoom"); gl.addWidget(self.btn_zoom, 6, 0, 1, 2)
        v.addWidget(g)

        self.lbl_nch = QLabel(""); self.lbl_nch.setObjectName("muted")
        self.lbl_status = QLabel(""); self.lbl_status.setWordWrap(True)
        self.lbl_help = QLabel(""); self.lbl_help.setWordWrap(True); self.lbl_help.setObjectName("muted")
        v.addWidget(self.lbl_nch); v.addWidget(self.lbl_status); v.addWidget(self.lbl_help); v.addStretch(1)

        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setWidget(panel); sa.setFixedWidth(385)
        sa.setFrameShape(QScrollArea.Shape.NoFrame)
        root.addWidget(sa)

        self.btn_compute.clicked.connect(lambda: self.run_compute(keep_manual=True))
        self.btn_cancel.clicked.connect(lambda: self.worker and self.worker.cancel())
        self.btn_undo.clicked.connect(self.undo); self.btn_redo.clicked.connect(self.redo)
        self.btn_rst_nd.clicked.connect(self.reset_manual)
        self.btn_rst_bad.clicked.connect(self.restore_bads)
        self.btn_zoom.clicked.connect(lambda: self.update_all(reset_zoom=True))
        for b in (self.btn_edit, self.btn_badm, self.btn_insp):
            b.toggled.connect(self._refresh_help)
        for w in (self.chk_sig, self.chk_log):
            w.toggled.connect(lambda *_: self.update_all())
        self.cb_map.currentIndexChanged.connect(lambda *_: self.update_all())
        self.cb_cmap.currentIndexChanged.connect(lambda *_: self.update_all())
        self.slider.valueChanged.connect(lambda *_: self.update_all())
        self.sp_show.valueChanged.connect(lambda *_: self.update_all())
        self.sp_win.valueChanged.connect(self._upd_res)
        self.rb_hfn.toggled.connect(self._mode_hint)
        # Modifier un paramètre ne déclenche AUCUN calcul : seul « Calculer » actualise les résultats.
        for w in (self.sp_win, self.sp_step, self.sp_hf0, self.sp_hf1, self.sp_lf0, self.sp_lf1,
                  self.sp_bias, self.sp_thr, self.sp_decay, self.sp_eiwin):
            w.valueChanged.connect(self._update_compute_state)
        self.rb_hfn.toggled.connect(self._update_compute_state)
        self._refresh_help()

    # ================================================================== données
    def set_data(self, data, names, fs, t_off, gains=None):
        self.data = np.ascontiguousarray(data, dtype=np.float32)
        self.names = list(names)
        self.fs, self.t_off = float(fs), float(t_off)
        self.n_ch = len(names)
        self.times = np.arange(self.data.shape[1]) / self.fs + self.t_off
        self.scale = float(np.percentile(np.abs(self.data[:, ::7]), 98)) or 100.0
        self.amp = 1.0
        self.er = self.un = self.times_er = None
        self.nd_auto = np.full(self.n_ch, np.nan)
        self.nd_manual = np.full(self.n_ch, np.nan)
        self.nd_removed = np.zeros(self.n_ch, bool)
        self.bad_mask = np.zeros(self.n_ch, bool)
        self.computed = np.zeros(self.n_ch, bool)
        self._computed_key = None; self._applied = None; self._last_dirty = False
        self.gains = np.array([float((gains or {}).get(n, 1.0)) for n in names])
        self.ei_norm = np.zeros(self.n_ch); self.n0 = None
        self._undo.clear(); self._redo.clear()
        self._inspect_idx = None
        self.sp_win.blockSignals(True)
        self.sp_win.setValue(int(round(self.fs))); self.sp_step.setValue(max(1, int(round(self.fs / 4))))
        self.sp_eiwin.blockSignals(True); self.sp_eiwin.setValue(int(round(5 * self.fs))); self.sp_eiwin.blockSignals(False)
        self.sp_win.blockSignals(False)
        nyq = self.fs / 2 - 1
        for s in (self.sp_hf0, self.sp_hf1, self.sp_lf0, self.sp_lf1):
            s.setMaximum(max(20.0, nyq))
        self.sp_hf1.setValue(min(97.0, max(20.0, nyq)))
        self.lbl_sr.setText(f"Fs : {self.fs:.0f} Hz")
        self._upd_res()
        self.pw.setLimits(xMin=self.times[0], xMax=self.times[-1], minXRange=0.5,
                          maxXRange=self.times[-1] - self.times[0])
        self.tscroll.set_limits(self.times[0], self.times[-1])
        self.lbl_status.setText("Réglez les paramètres puis cliquez sur « Calculer ».")
        self.p_spec.clear(); self.p_er.clear(); self.p_spec.addItem(self.spec_img); self.spec_img.hide()
        self.update_all(reset_zoom=True)

    def _upd_res(self):
        if self.fs:
            self.lbl_res.setText(f"Résolution : {self.fs / max(1, self.sp_win.value()):.2f} Hz")

    def _mode_hint(self, on):
        if on:
            self.lbl_status.setText("Mode HF/(HF+LF) : l'ER est borné dans [0, 1] — adaptez Bias et Seuil en conséquence.")

    def _refresh_help(self):
        if self.btn_edit.isChecked():
            t = "Éditer Nd : clic gauche sur le signal = fixer Nd · clic droit = pas d'onset (re-clic droit = retour auto) · clic sur un label = exclure."
        elif self.btn_badm.isChecked():
            t = "Marquer BAD : clic sur un canal ou son label pour l'exclure du calcul."
        else:
            t = "Inspecter : clic sur un canal = le sélectionner et ouvrir le panneau spectrogramme/ER. Molette sur un label = gain de ce canal. Clic sur un label = exclure."
        self.lbl_help.setText(t)

    # ================================================================== état
    def visible_indices(self):
        return np.where(~self.bad_mask)[0] if self.bad_mask is not None else np.array([], int)

    def effective_nds(self):
        eff = np.where(~np.isnan(self.nd_manual), self.nd_manual, self.nd_auto)
        eff[self.nd_removed] = np.nan
        eff[self.bad_mask] = np.nan
        eff[~self.computed] = np.nan          # canal sans ER calculé : pas de Nd
        return eff

    def _snapshot(self):
        return (self.bad_mask.copy(), self.nd_manual.copy(), self.nd_removed.copy())

    def _push_undo(self):
        self._undo.append(self._snapshot()); self._redo.clear()
        del self._undo[:-100]

    def _restore(self, snap):
        self.bad_mask, self.nd_manual, self.nd_removed = (s.copy() for s in snap)
        self._after_edit()

    def _needs_compute(self):
        return self.er is not None and bool(np.any(~self.computed & ~self.bad_mask))

    def _after_edit(self):
        """Annuler/rétablir/restaurer : met à jour l'EI avec les paramètres déjà validés (aucun nouveau calcul)."""
        self._recompute_ei(); self.update_all()

    def undo(self):
        if self._undo:
            self._redo.append(self._snapshot()); self._restore(self._undo.pop())

    def redo(self):
        if self._redo:
            self._undo.append(self._snapshot()); self._restore(self._redo.pop())

    def reset_manual(self):
        if self.data is None:
            return
        self._push_undo()
        self.nd_manual[:] = np.nan; self.nd_removed[:] = False
        self._recompute_ei(); self.update_all()

    def restore_bads(self):
        if self.data is None:
            return
        self._push_undo()
        self.bad_mask[:] = False
        self._after_edit()

    def _recompute_ei(self, refresh=False):
        if self.er is None:
            return
        pr = self.applied_params()               # paramètres du dernier « Calculer », pas ceux en cours de saisie
        _, self.ei_norm, self.n0 = dsp.compute_ei(self.times_er, self.er, self.effective_nds(), self.bad_mask,
                                                  H_sec=pr["ei_win"] / self.fs, decay_sec=pr["decay"])
        if refresh:
            self.update_all()
        self.changed.emit()

    # ================================================================== calcul
    # ------------------------------------------------------------------ état du bouton « Calculer »
    def _er_key(self):
        return (self.sp_win.value(), self.sp_step.value(), self.sp_hf0.value(), self.sp_hf1.value(),
                self.sp_lf0.value(), self.sp_lf1.value(), self.rb_hfn.isChecked())

    def _param_key(self):
        return self._er_key() + (self.sp_bias.value(), self.sp_thr.value(), self.sp_decay.value(), self.sp_eiwin.value())

    def is_dirty(self):
        """Vrai si les résultats affichés ne correspondent plus aux paramètres/canaux actuels."""
        if self.data is None:
            return False
        return self.er is None or self._computed_key != self._param_key() or self._needs_compute()

    def stale_reason(self):
        if self.er is None:
            return ""
        if self.worker is not None:
            return "busy"
        return "dirty" if self.is_dirty() else ""

    def is_stale(self):
        return self.stale_reason() != ""

    def applied_params(self):
        return dict(self._applied) if self._applied else self.params()

    def _update_compute_state(self, *_):
        """« Calculer » n'est actif que s'il y a quelque chose à calculer ; aucun calcul n'est lancé ici."""
        has = self.data is not None
        dirty = self.is_dirty() if has else False
        self.btn_compute.setEnabled(has and self.worker is None and dirty)
        if not has or self.worker is not None:
            return
        if self.er is None:
            msg = "Réglez les paramètres puis cliquez sur « Calculer »."
        elif dirty:
            if self._computed_key == self._param_key():          # seuls des canaux restaurés manquent
                msg = "⚠ Canaux restaurés sans ER — cliquez sur « Calculer » pour les intégrer."
            else:
                msg = "⚠ Paramètres modifiés — cliquez sur « Calculer » pour actualiser les résultats."
        else:
            msg = None
        if msg is not None and self.rb_hfn.isChecked():
            msg += "  Mode HF/(HF+LF) : ER borné dans [0, 1], adaptez Bias et Seuil."
        if msg is not None:
            self.lbl_status.setText(msg)
        else:
            self._status_summary()
        if dirty != self._last_dirty:
            self._last_dirty = dirty
            self._update_live_results()
            self.changed.emit()                              # met à jour la bannière de l'onglet Résultats

    def _status_summary(self):
        pr = self.applied_params()
        n_det = int(np.sum(~np.isnan(self.effective_nds())))
        self.lbl_status.setText(
            f"Résultats à jour · fenêtre {pr['win']} pts · ν = {pr['bias']:g} · λ = {pr['threshold']:g} — "
            f"{n_det}/{int((~self.bad_mask).sum())} canaux avec Nd" +
            (f" — N0 = {self.n0:.2f} s." if self.n0 is not None else " — aucune détection avec ces seuils."))

    # ------------------------------------------------------------------ calcul (uniquement au clic)
    def run_compute(self, keep_manual=True):
        if self.data is None or self.worker is not None:
            return
        for w in (self.sp_win, self.sp_step, self.sp_hf0, self.sp_hf1, self.sp_lf0, self.sp_lf1,
                  self.sp_bias, self.sp_thr, self.sp_decay, self.sp_eiwin):
            w.interpretText()                            # valeur tapée mais pas encore validée (Entrée)
        fs, data = self.fs, self.data
        keep = self.visible_indices()                    # les BAD sont exclus du calcul
        if len(keep) == 0:
            return
        mode = "HF/(HF+LF)" if self.rb_hfn.isChecked() else "HF/LF"
        win, step = self.sp_win.value(), self.sp_step.value()
        lf, hf = (self.sp_lf0.value(), self.sp_lf1.value()), (self.sp_hf0.value(), self.sp_hf1.value())
        bias, thr = self.sp_bias.value(), self.sp_thr.value()
        key, applied = self._param_key(), self.params()
        sub = data[keep]

        def job(progress, cancelled):
            t, er = dsp.compute_er(sub, fs, win, step, lf, hf, mode, progress, cancelled)
            idx, un = dsp.page_hinkley(er, bias, thr)
            return t, er, idx, un

        self.worker = Worker(job, self)
        self.worker.progress.connect(self.progress)
        self.worker.done.connect(lambda res: self._compute_done(res, keep, keep_manual, key, applied))
        self.worker.failed.connect(self._compute_failed)
        self.btn_cancel.setEnabled(True)
        self._update_compute_state()                     # grise « Calculer » pendant le calcul
        self.busy.emit(True)
        self.changed.emit()
        self.worker.start()

    def _finish_worker(self):
        self.worker = None
        self.btn_cancel.setEnabled(False)
        self.busy.emit(False)
        self._update_compute_state()

    def _compute_failed(self, msg):
        self._finish_worker()
        self.changed.emit()
        if msg:
            QMessageBox.critical(self, "Erreur de calcul", msg)
        else:
            self.lbl_status.setText("Calcul annulé.")

    def _compute_done(self, res, keep, keep_manual, key, applied):
        t, er_k, idx, un_k = res
        n_t = er_k.shape[1]
        self.times_er = t + self.t_off
        self.er = np.ones((self.n_ch, n_t), np.float32); self.un = np.zeros((self.n_ch, n_t), np.float32)
        self.er[keep] = er_k; self.un[keep] = un_k
        self.computed[:] = False; self.computed[keep] = True
        self._computed_key, self._applied = key, applied
        self.nd_auto = np.full(self.n_ch, np.nan)
        ok = idx >= 0
        self.nd_auto[keep[ok]] = self.times_er[idx[ok]]
        if not keep_manual:
            self.nd_manual[:] = np.nan; self.nd_removed[:] = False
            self._undo.clear(); self._redo.clear()
        if self._pending:
            self._apply_pending()
        self._recompute_ei()
        self._finish_worker()                            # bouton grisé : les résultats sont à jour
        self.update_all()
        self._update_live_results()
        self.changed.emit()
        if self._inspect_idx is not None:
            self._update_inspector()

    # ================================================================== rendu
    def _tick_label(self, i):
        g = self.gains[i]
        return self.names[i] + (f" ×{g:.1f}" if abs(g - 1.0) > 0.02 else "")

    def _update_sel_band(self):
        ch = self._inspect_idx
        rows = np.where(self._vis == ch)[0] if ch is not None else []
        if len(rows):
            r = int(rows[0])
            self.sel_band.setRegion((r - 0.5, r + 0.5)); self.sel_band.show()
        else:
            self.sel_band.hide()
        if ch is None:
            self.lbl_sel.setText("Canal : — (clic en mode Inspecter · molette sur un label = gain)")
        else:
            self.lbl_sel.setText(f"Canal : {self.names[ch]}  (gain ×{self.gains[ch]:.2f})")

    def _select(self, ch, open_inspector=False):
        self._inspect_idx = ch
        if open_inspector and not self.btn_spec.isChecked():
            self.btn_spec.setChecked(True)               # déclenche _toggle_inspector
        self._update_sel_band()
        self._update_inspector()

    def _chan_gain(self, factor, ch=None):
        ch = self._inspect_idx if ch is None else ch
        if ch is None:
            return
        self.gains[ch] = 1.0 if factor is None else float(np.clip(self.gains[ch] * factor, 0.02, 50.0))
        self.pw.getAxis("left").setTicks([[(r, self._tick_label(i)) for r, i in enumerate(self._vis)]])
        self._update_sel_band()
        self._render_traces()

    def _wheel_gain(self, row, delta):
        ch = self._row_to_channel(row)
        if ch is not None:
            self._inspect_idx = ch
            self._chan_gain(1.15 if delta > 0 else 1 / 1.15, ch)

    def _reset_gains(self):
        self.gains[:] = 1.0
        self.update_all()

    def _toggle_inspector(self, on):
        self.bottom.setVisible(on)
        if on:
            self.split.setSizes([max(300, self.split.height() - 260), 260])
            self._update_inspector()

    def _amp(self, f):
        self.amp *= f
        self._render_traces()

    def _apply_yrange(self, *_):
        n_vis = len(self._vis)
        if n_vis == 0:
            return
        v = self.vscroll.value()
        n_show = min(self.sp_show.value(), n_vis)
        self.pw.setYRange(v - 0.5, v + n_show - 0.5, padding=0)

    def update_all(self, reset_zoom=False):
        if self.data is None:
            return
        self._update_compute_state()
        p = self.theme.pal
        self._vis = vis = self.visible_indices()
        n_vis = len(vis)
        self.lbl_nch.setText(f"{n_vis} canaux actifs · {self.n_ch - n_vis} exclus")
        if n_vis == 0:
            self.layer.clear(); self.img.hide()
            return
        n_show = min(self.sp_show.value(), n_vis)
        self.vscroll.blockSignals(True)
        self.vscroll.setRange(0, max(0, n_vis - n_show)); self.vscroll.setPageStep(n_show)
        self.vscroll.blockSignals(False)
        if reset_zoom:
            self.pw.setXRange(self.times[0], self.times[-1], padding=0)
        self._apply_yrange()

        self.pw.getAxis("left").setTicks([[(r, self._tick_label(i)) for r, i in enumerate(vis)]])
        self._update_sel_band()

        # carte ER / UN
        mode = self.cb_map.currentIndex()
        show_map = self.er is not None and mode in (0, 1)
        if show_map:
            if mode == 1:
                mat = self.un[vis]
            else:
                mat = self.er[vis]
                if self.chk_log.isChecked():
                    mat = np.log10(np.maximum(mat, 1e-6))
            lo, hi = np.percentile(mat, [2, 98])
            hi = lo + (hi - lo) / max(0.1, self.slider.value() / 100.0)
            if hi <= lo:
                hi = lo + 1e-6
            self.img.setImage(np.ascontiguousarray(mat.T), autoLevels=False)
            self.img.setLookupTable(pg.colormap.get(self.cb_cmap.currentText()).getLookupTable(0.0, 1.0, 256))
            self.img.setLevels([float(lo), float(hi)])
            self.img.setRect(QRectF(self.times_er[0], -0.5, self.times_er[-1] - self.times_er[0], n_vis))
            self.img.show()
        else:
            self.img.hide()
        self.layer.restyle(p["trace_on_map"] if show_map else p["trace"], p["trace_bad"])

        # marqueurs Nd / N0
        eff = self.effective_nds()
        ax, ay, mx, my = [], [], [], []
        for r, i in enumerate(vis):
            if np.isnan(eff[i]):
                continue
            if not np.isnan(self.nd_manual[i]):
                mx.append(eff[i]); my.append(r)
            else:
                ax.append(eff[i]); ay.append(r)
        self.sc_auto.setData(x=ax, y=ay, pen=pg.mkPen(p["auto_mark"], width=2), brush=pg.mkBrush(None))
        self.sc_man.setData(x=mx, y=my, pen=pg.mkPen(p["manual_mark"], width=2), brush=pg.mkBrush(None))
        if self.n0 is not None:
            self.n0_line.setPen(pg.mkPen(p["n0"], width=1.5, style=Qt.PenStyle.DashLine))
            self.n0_line.setValue(self.n0); self.n0_line.show()
        else:
            self.n0_line.hide()
        self.layer.good.setVisible(self.chk_sig.isChecked()); self.layer.bad.setVisible(False)
        self._render_traces()
        self._update_live_results()

    def _update_live_results(self):
        p, pw = self.theme.pal, self.pw_live
        pw.clear()
        if self.er is None:
            style_plot(pw, p, title="Cliquez sur « Calculer »")
            pw.getAxis("left").setTicks([[]])
            return
        rows = [r for r in self.build_rows() if r["EI_norm"] > 0][:10]
        n = len(rows)
        if n:
            vals = np.array([r["EI_norm"] for r in rows])
            brushes = [pg.mkBrush(p["bar_hi"]) if v >= 0.3 else pg.mkBrush(p["bar_lo"]) for v in vals]
            pw.addItem(pg.BarGraphItem(x0=0, y=np.arange(n), height=0.66, width=vals, brushes=brushes, pen=None))
        pw.getAxis("left").setTicks([[(i, r["channel"]) for i, r in enumerate(rows)]])
        pw.setXRange(0, 1.05, padding=0); pw.setYRange(-0.6, max(0.6, n - 0.4), padding=0)
        n0 = f" · N0 = {self.n0:.1f} s" if self.n0 is not None else ""
        dirty = self.stale_reason() == "dirty"
        style_plot(pw, p, title=("Aucun canal avec Nd" if n == 0 else f"Top {n}{n0}") + (" — non actualisé" if dirty else ""))
        if dirty:
            pw.getPlotItem().setTitle(pw.getPlotItem().titleLabel.text, color=p["warn"])

    def _render_traces(self):
        if self.data is None or not self.chk_sig.isChecked() or len(self._vis) == 0:
            return
        (x0, x1), (y0, y1) = self.pw.getViewBox().viewRange()
        n_vis = len(self._vis)
        r0 = max(0, int(np.floor(min(y0, y1) + 0.5)))
        r1 = min(n_vis, int(np.ceil(max(y0, y1) - 0.5)) + 1)
        if r1 <= r0:
            return
        i0 = max(0, int((x0 - self.t_off) * self.fs) - 1)
        i1 = min(self.data.shape[1], int((x1 - self.t_off) * self.fs) + 2)
        if i1 - i0 < 2:
            return
        rows = np.arange(r0, r1)
        sub = self.data[self._vis[r0:r1], i0:i1]
        pos, Y = dsp.peak_envelope(sub, max(400, int(self.pw.width())))
        t = self.t_off + (i0 + pos) / self.fs
        g = self.gains[self._vis[r0:r1]][:, None]
        Y = Y / self.scale * 0.42 * self.amp * g + rows[:, None]
        self.layer.set_data(t, Y, rows, np.zeros(len(rows), bool))

    # ================================================================== interactions
    def _row_to_channel(self, row):
        return int(self._vis[row]) if 0 <= row < len(self._vis) else None

    def _on_click(self, ev):
        if self.data is None or len(self._vis) == 0:
            return
        vb = self.pw.getViewBox()
        in_label = self.pw.getAxis("left").sceneBoundingRect().contains(ev.scenePos())
        in_plot = vb.sceneBoundingRect().contains(ev.scenePos())
        if not (in_label or in_plot):
            return
        pos = vb.mapSceneToView(ev.scenePos())
        ch = self._row_to_channel(int(round(pos.y())))
        if ch is None:
            return
        left = ev.button() == Qt.MouseButton.LeftButton
        right = ev.button() == Qt.MouseButton.RightButton

        if left and (in_label or self.btn_badm.isChecked()):
            if len(self._vis) > 1:
                self._push_undo(); self.bad_mask[ch] = True
                self._recompute_ei(); self.update_all()
            return
        if not in_plot:
            return
        if self.btn_edit.isChecked() and self.er is not None:
            if left and self.times[0] <= pos.x() <= self.times[-1]:
                self._push_undo(); self.nd_manual[ch] = float(pos.x()); self.nd_removed[ch] = False
            elif right:
                self._push_undo()
                if self.nd_removed[ch] or not np.isnan(self.nd_manual[ch]):
                    self.nd_removed[ch] = False; self.nd_manual[ch] = np.nan
                else:
                    self.nd_removed[ch] = True
            else:
                return
            self._recompute_ei(); self.update_all()
            if self._inspect_idx == ch:
                self._update_inspector()
        elif self.btn_insp.isChecked() and left:
            self._select(ch, open_inspector=True)

    # ================================================================== inspecteur
    def _update_inspector(self):
        ch = self._inspect_idx
        if ch is None or self.data is None or not self.btn_spec.isChecked():
            return
        p = self.theme.pal
        style_plot(self.p_spec, p, title=f"{self.names[ch]} — spectrogramme (dB)")
        t, f, S = dsp.spectrogram_db(self.data[ch], self.fs)
        lo, hi = np.percentile(S, [5, 99.5])
        self.spec_img.setImage(np.ascontiguousarray(S.T), autoLevels=False)
        self.spec_img.setLookupTable(pg.colormap.get(self.cb_cmap.currentText()).getLookupTable(0.0, 1.0, 256))
        self.spec_img.setLevels([float(lo), float(hi)])
        self.spec_img.setRect(QRectF(self.t_off + t[0], f[0], t[-1] - t[0], f[-1] - f[0]))
        self.spec_img.show()
        self.p_spec.setLimits(yMin=0, yMax=f[-1])
        self.p_spec.setYRange(0, f[-1], padding=0)

        self.p_er.clear()
        style_plot(self.p_er, p)
        if self.er is None:
            self.p_er.setTitle("Lancez « Calculer » pour afficher ER / UN", color=p["muted"])
            return
        use_un = self.cb_map.currentIndex() == 1
        y = self.un[ch] if use_un else self.er[ch]
        if not use_un and self.chk_log.isChecked():
            y = np.log10(np.maximum(y, 1e-6))
        self.p_er.plot(self.times_er, y, pen=pg.mkPen(p["accent"], width=1.6))
        self.p_er.setTitle(("UN (Page-Hinkley)" if use_un else "Energy Ratio" + (" (log10)" if self.chk_log.isChecked() else "")),
                           color=p["text"])
        if use_un:
            self.p_er.addItem(pg.InfiniteLine(pos=self.sp_thr.value(), angle=0,
                                              pen=pg.mkPen(p["thresh"], style=Qt.PenStyle.DashLine)))
        nd = self.effective_nds()[ch]
        if not np.isnan(nd):
            col = p["manual_mark"] if not np.isnan(self.nd_manual[ch]) else p["auto_mark"]
            self.p_er.addItem(pg.InfiniteLine(pos=nd, angle=90, pen=pg.mkPen(col, width=2)))

    # ================================================================== résultats / état
    def build_rows(self):
        rows = []
        eff = self.effective_nds()
        for i in self.visible_indices():
            rows.append(dict(channel=self.names[i],
                             Nd_auto_s=None if np.isnan(self.nd_auto[i]) else float(self.nd_auto[i]),
                             Nd_final_s=None if np.isnan(eff[i]) else float(eff[i]),
                             N0_s=self.n0, EI_norm=float(self.ei_norm[i])))
        rows.sort(key=lambda r: r["EI_norm"], reverse=True)
        return rows

    def params(self):
        return dict(win=self.sp_win.value(), step=self.sp_step.value(),
                    hf=[self.sp_hf0.value(), self.sp_hf1.value()], lf=[self.sp_lf0.value(), self.sp_lf1.value()],
                    mode="HF/(HF+LF)" if self.rb_hfn.isChecked() else "HF/LF",
                    bias=self.sp_bias.value(), threshold=self.sp_thr.value(), decay=self.sp_decay.value(),
                    ei_win=self.sp_eiwin.value())

    def get_state(self):
        if self.data is None:
            return None
        return dict(params=self.params(), computed=self.er is not None,
                    gains={self.names[i]: float(self.gains[i]) for i in range(self.n_ch) if abs(self.gains[i] - 1) > 1e-6},
                    bad=[self.names[i] for i in np.where(self.bad_mask)[0]],
                    nd_manual={self.names[i]: float(self.nd_manual[i]) for i in range(self.n_ch)
                               if not np.isnan(self.nd_manual[i])},
                    nd_removed=[self.names[i] for i in np.where(self.nd_removed)[0]])

    def set_state(self, st):
        p = st.get("params", {})
        self.sp_win.setValue(p.get("win", self.sp_win.value())); self.sp_step.setValue(p.get("step", self.sp_step.value()))
        self.sp_hf0.setValue(p.get("hf", [12.4, 97])[0]); self.sp_hf1.setValue(p.get("hf", [12.4, 97])[1])
        self.sp_lf0.setValue(p.get("lf", [3.5, 12.4])[0]); self.sp_lf1.setValue(p.get("lf", [3.5, 12.4])[1])
        (self.rb_hfn if p.get("mode") == "HF/(HF+LF)" else self.rb_hflf).setChecked(True)
        self.sp_bias.setValue(p.get("bias", 0.5)); self.sp_thr.setValue(p.get("threshold", 15.0))
        self.sp_decay.setValue(p.get("decay", 1.0)); self.sp_eiwin.setValue(p.get("ei_win", self.sp_eiwin.value()))
        idx = {n: i for i, n in enumerate(self.names)}
        for n in st.get("bad", []):
            if n in idx:
                self.bad_mask[idx[n]] = True
        for n, g in st.get("gains", {}).items():
            if n in idx:
                self.gains[idx[n]] = g
        self._pending = (st.get("nd_manual", {}), st.get("nd_removed", []))
        if st.get("computed"):
            self.update_all(); self.run_compute()
        else:
            self._apply_pending(); self.update_all()

    def _apply_pending(self):
        if not self._pending:
            return
        man, rem = self._pending
        self._pending = None
        idx = {n: i for i, n in enumerate(self.names)}
        for n, v in man.items():
            if n in idx:
                self.nd_manual[idx[n]] = v
        for n in rem:
            if n in idx:
                self.nd_removed[idx[n]] = True

    def restyle(self):
        p = self.theme.pal
        style_plot(self.pw, p)
        style_plot(self.p_spec, p); style_plot(self.p_er, p); style_plot(self.pw_live, p)
        self.insp.setBackground(p["bg"])
        self.layer.restyle(p["trace"], p["trace_bad"])
        self.sel_band.setBrush(pg.mkBrush(*p["sel"]))
        if self.data is not None:
            self.update_all()
            if self._inspect_idx is not None:
                self._update_inspector()
