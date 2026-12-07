"""Fenêtre principale : un seul espace de travail à 3 onglets (Signal → Analyse → Résultats)."""
import json
import os

import numpy as np
from PyQt6.QtGui import QAction, QActionGroup, QKeySequence
from PyQt6.QtWidgets import (QFileDialog, QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton,
                             QTabWidget)

from . import __version__, dsp
from .analysis_tab import AnalysisTab
from .dialogs import ChannelSelectDialog
from .edf_io import EdfSource
from .results_tab import ResultsTab
from .signal_tab import SignalTab
from .workers import Worker


class MainWindow(QMainWindow):
    def __init__(self, theme):
        super().__init__()
        self.theme = theme
        self.setWindowTitle(f"EI Studio {__version__} — Epileptogenicity Index (SEEG)")
        self.resize(1560, 940)
        self.src = None
        self.edf_path = None
        self._worker = None
        self._pending_session = None
        self._window = (0.0, 0.0)

        self.tabs = QTabWidget()
        self.signal_tab = SignalTab(theme)
        self.analysis_tab = AnalysisTab(theme)
        self.results_tab = ResultsTab(theme, self.analysis_tab)
        self.tabs.addTab(self.signal_tab, "①  Signal && fenêtre")
        self.tabs.addTab(self.analysis_tab, "②  Analyse EI")
        self.tabs.addTab(self.results_tab, "③  Résultats")
        for i in (1, 2):
            self.tabs.setTabEnabled(i, False)
        self.setCentralWidget(self.tabs)

        sb = self.statusBar()
        self.lbl_status = QLabel("Ouvrez un fichier EDF (Ctrl+O).")
        self.bar = QProgressBar(); self.bar.setFixedWidth(220); self.bar.setVisible(False)
        self.btn_cancel = QPushButton("Annuler"); self.btn_cancel.setVisible(False)
        sb.addWidget(self.lbl_status, 1); sb.addPermanentWidget(self.bar); sb.addPermanentWidget(self.btn_cancel)
        self.btn_cancel.clicked.connect(self._cancel)

        self._build_menus()
        self.signal_tab.montageChanged.connect(self._on_montage_changed)
        self.signal_tab.analyseRequested.connect(self.analyse_window)
        self.analysis_tab.changed.connect(self._on_ei_changed)
        self.analysis_tab.progress.connect(self._on_progress)
        self.analysis_tab.busy.connect(self._on_busy)
        self.tabs.currentChanged.connect(self._on_tab)
        theme.changed.connect(self._on_theme)

    # ------------------------------------------------------------------ menus
    def _build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("&Fichier")
        for text, key, fn in (("Ouvrir un EDF…", "Ctrl+O", self.open_edf_dialog),
                              ("Ouvrir une session…", "Ctrl+Shift+O", self.load_session),
                              ("Enregistrer la session…", "Ctrl+S", self.save_session),
                              ("Rapport PDF…", "Ctrl+P", lambda: self.results_tab.export_pdf()),
                              ("Quitter", "Ctrl+Q", self.close)):
            a = QAction(text, self); a.setShortcut(QKeySequence(key)); a.triggered.connect(fn); m.addAction(a)
        v = mb.addMenu("&Affichage")
        t = v.addMenu("Thème")
        grp = QActionGroup(self)
        for label, mode in (("Automatique (système)", "auto"), ("Sombre", "dark"), ("Clair", "light")):
            a = QAction(label, self, checkable=True); a.setChecked(self.theme.mode == mode)
            a.triggered.connect(lambda _=False, md=mode: self.theme.set_mode(md))
            grp.addAction(a); t.addAction(a)
        h = mb.addMenu("&Aide")
        a = QAction("À propos", self); a.triggered.connect(self._about); h.addAction(a)

    def _about(self):
        QMessageBox.information(
            self, "À propos",
            f"EI Studio {__version__}\nImplémentation de l'Epileptogenicity Index (Bartolomei et al., Brain 2008).\n\n"
            "Outil de recherche : les résultats ne sont pas validés pour un usage diagnostique.")

    def _on_theme(self, _):
        for t in (self.signal_tab, self.analysis_tab, self.results_tab):
            t.restyle()

    # ------------------------------------------------------------------ travail en arrière-plan
    def _run(self, fn, on_done, label):
        if self._worker is not None:
            return
        w = Worker(fn, self)
        self._worker = w
        self.lbl_status.setText(label)
        self.bar.setValue(0); self.bar.setVisible(True); self.btn_cancel.setVisible(True)
        w.progress.connect(self._on_progress)
        w.done.connect(lambda res: (self._end_worker(), on_done(res)))
        w.failed.connect(self._worker_failed)
        w.start()

    def _end_worker(self):
        self._worker = None
        self.bar.setVisible(False); self.btn_cancel.setVisible(False)

    def _worker_failed(self, msg):
        self._end_worker()
        self._pending_session = None
        if msg:
            QMessageBox.critical(self, "Erreur", msg)
        self.lbl_status.setText("Opération interrompue." if not msg else "Erreur.")

    def _cancel(self):
        if self._worker:
            self._worker.cancel()
        if self.analysis_tab.worker:
            self.analysis_tab.worker.cancel()

    def _on_progress(self, v, msg):
        self.bar.setVisible(True); self.bar.setValue(v)
        if msg:
            self.lbl_status.setText(msg)

    def _on_busy(self, on):
        self.bar.setVisible(on); self.btn_cancel.setVisible(on)
        if not on:
            self.lbl_status.setText("Prêt.")

    # ------------------------------------------------------------------ ouverture EDF
    def open_edf_dialog(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Ouvrir un EDF", "", "EDF (*.edf *.EDF);;Tous (*)")
        if fn:
            self.open_edf(fn)

    def open_edf(self, path, preselected_raw=None, session=None):
        if self._worker is not None:
            return
        # edflib interdit d'ouvrir deux fois le même fichier : on réutilise la source déjà ouverte
        reuse = self.src is not None and os.path.abspath(path) == os.path.abspath(self.edf_path or "")
        try:
            src = self.src if reuse else EdfSource(path)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Erreur de lecture EDF", str(e))
            return
        if preselected_raw is not None:
            sel = [c for c in src.channels if c.raw in set(preselected_raw)]
        else:
            dlg = ChannelSelectDialog(src.channels, parent=self)
            if dlg.exec() != dlg.DialogCode.Accepted:
                if not reuse:
                    src.close()
                return
            sel = dlg.selected()
        try:
            src.set_selection(sel)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Sélection invalide", str(e))
            if not reuse:
                src.close()
            return
        if self.src and not reuse:
            self.src.close()
        self.src, self.edf_path = src, path
        st = (session or {}).get("signal", {})
        if not reuse:
            self.signal_tab.gains.clear()        # nouveau fichier : gains individuels remis à 1
        self.signal_tab.apply_ui_state(st) if st else None
        self._pending_session = session
        self._load_montage(st.get("bipolar", True), window=tuple(st["window"]) if "window" in st else None,
                           bads=set(st.get("bads", [])))

    def _load_montage(self, bipolar, window=None, bads=None):
        try:
            derivs = self.src.derivations(bipolar)
        except ValueError as e:
            if bipolar:
                QMessageBox.information(self, "Montage", f"{e}\nPassage en montage monopolaire.")
                self.signal_tab.chk_bip.blockSignals(True); self.signal_tab.chk_bip.setChecked(False)
                self.signal_tab.chk_bip.blockSignals(False)
                derivs = self.src.derivations(False); bipolar = False
            else:
                QMessageBox.critical(self, "Erreur", str(e)); return
        src = self.src

        def job(progress, cancelled):
            ov_t, ov_mm = src.overview(derivs, 4000, progress, cancelled)
            return derivs, ov_t, ov_mm

        def done(res):
            d, ot, omm = res
            self.signal_tab.set_data(src, d, ot, omm, bads=bads, window=window)
            self.tabs.setTabEnabled(1, False); self.tabs.setTabEnabled(2, False)
            self.tabs.setCurrentWidget(self.signal_tab)
            self.lbl_status.setText(
                f"{os.path.basename(self.edf_path)} — {len(src.selected)} canaux SEEG sur {src.n_total}, "
                f"{src.duration:.0f} s @ {src.sfreq:.0f} Hz, {len(d)} dérivations")
            sess = self._pending_session
            if sess and sess.get("analysis") is not None:
                t0, t1 = sess["signal"]["window"]
                self.analyse_window(t0, t1)

        self._run(job, done, "Construction de l'aperçu global…")

    def _on_montage_changed(self, bip):
        if self.src is None:
            return
        st = self.signal_tab.get_state()
        keep = {b for b in st["bads"] if "-" not in b} if not bip else set(b for b in st["bads"] if "-" not in b)
        if len(keep) != len(st["bads"]):
            self.lbl_status.setText("Les canaux BAD bipolaires ont été retirés lors du changement de montage.")
        self._pending_session = None
        self._load_montage(bip, window=tuple(st["window"]), bads=keep)

    # ------------------------------------------------------------------ préparation de l'analyse
    def analyse_window(self, t0, t1):
        st = self.signal_tab
        if self.src is None or self._worker is not None:
            return
        if t1 - t0 < 2.0:
            QMessageBox.warning(self, "Fenêtre invalide", "La fenêtre doit durer au moins 2 secondes.")
            return
        kept = [d for d in st.derivs if not st._is_bad(d)]
        if not kept:
            QMessageBox.warning(self, "Aucun canal", "Tous les canaux ont été marqués BAD.")
            return
        notch_on, hz = st.notch_params()
        src = self.src
        fs, dur = src.sfreq, src.duration

        def job(progress, cancelled):
            pad = 3.0 if notch_on else 0.0
            ta, tb = max(0.0, t0 - pad), min(dur, t1 + pad)
            progress(10, "Lecture de la fenêtre dans l'EDF…")
            data, ts = src.read_block(kept, ta, tb)
            if notch_on:
                progress(45, f"Filtre notch {hz:.0f} Hz + harmoniques…")
                data = dsp.notch_filter(data, fs, hz, cancelled=cancelled)
            i0 = int(round((t0 - ts) * fs)); i1 = min(data.shape[1], i0 + int(round((t1 - t0) * fs)))
            return np.ascontiguousarray(data[:, i0:i1]), ts + i0 / fs

        def done(res):
            data, t_off = res
            self._window = (t0, t1)
            self.analysis_tab.set_data(data, [d.name for d in kept], fs, t_off, gains=dict(self.signal_tab.gains))
            self.results_tab.meta = dict(file=self.edf_path, window=[t0, t1], bipolar=self.signal_tab.chk_bip.isChecked(),
                                         notch_txt=f"{hz:.0f} Hz + harmoniques" if notch_on else "non")
            self.tabs.setTabEnabled(1, True); self.tabs.setTabEnabled(2, True)
            self.tabs.setCurrentWidget(self.analysis_tab)
            self.lbl_status.setText(f"Fenêtre {t0:.1f} → {t1:.1f} s prête ({len(kept)} canaux).")
            sess = self._pending_session
            if sess and sess.get("analysis") is not None:
                self.analysis_tab.set_state(sess["analysis"])
            self._pending_session = None

        self._run(job, done, "Préparation de la fenêtre…")

    def _on_ei_changed(self):
        self.results_tab.refresh()          # toujours à jour, même si l'onglet n'est pas affiché

    def _on_tab(self, i):
        if self.tabs.widget(i) is self.results_tab:
            self.results_tab.refresh()

    # ------------------------------------------------------------------ sessions
    def save_session(self):
        if self.src is None:
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Enregistrer la session", "session_EI.json", "Session (*.json)")
        if not fn:
            return
        sess = dict(version=1, edf=self.edf_path, selected_raw=[c.raw for c in self.src.selected],
                    signal=self.signal_tab.get_state(), analysis=self.analysis_tab.get_state())
        if self.analysis_tab.data is not None:
            sess["signal"]["window"] = list(self._window)
        with open(fn, "w", encoding="utf-8") as f:
            json.dump(sess, f, indent=1, ensure_ascii=False)
        self.lbl_status.setText(f"Session enregistrée : {os.path.basename(fn)}")

    def load_session(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Ouvrir une session", "", "Session (*.json)")
        if not fn:
            return
        try:
            with open(fn, encoding="utf-8") as f:
                sess = json.load(f)
            path = sess["edf"]
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Session illisible", str(e)); return
        if not os.path.exists(path):
            path, _ = QFileDialog.getOpenFileName(self, f"EDF introuvable ({os.path.basename(path)}) — le localiser",
                                                  "", "EDF (*.edf *.EDF)")
            if not path:
                return
        self.open_edf(path, preselected_raw=sess.get("selected_raw"), session=sess)

    def closeEvent(self, ev):
        self._cancel()
        for w in (self._worker, self.analysis_tab.worker):
            if w:
                w.wait(3000)
        if self.src:
            self.src.close()
        super().closeEvent(ev)
