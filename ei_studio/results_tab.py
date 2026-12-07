"""Onglet 3 — résultats : classement EI, carte par électrode, tableau, exports CSV / marqueurs / PDF."""
import csv
import datetime as dt
import os

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QPageSize, QPdfWriter, QTextDocument
from PyQt6.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                             QPushButton, QSlider, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget)

from .edf_io import parse_contact_name
from .theme import style_plot


class NumItem(QTableWidgetItem):
    def __init__(self, text, value):
        super().__init__(text)
        self.value = value
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other):
        return self.value < getattr(other, "value", 0.0)


class ResultsTab(QWidget):
    def __init__(self, theme, analysis):
        super().__init__()
        self.theme, self.analysis = theme, analysis
        self.rows = []
        self.meta = {}
        self._cells = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.lbl_stale = QLabel("")
        self.lbl_stale.setWordWrap(True)
        lay.addWidget(self.lbl_stale)
        bar = QHBoxLayout()
        self.chk_nz = QCheckBox("EI > 0 uniquement"); self.chk_nz.setChecked(True)
        self.sp_top = QSpinBox(); self.sp_top.setRange(5, 200); self.sp_top.setValue(30)
        self.sl_thr = QSlider(Qt.Orientation.Horizontal); self.sl_thr.setRange(5, 95); self.sl_thr.setValue(30)
        self.sl_thr.setFixedWidth(140)
        self.lbl_thr = QLabel("seuil 0.30")
        bar.addWidget(self.chk_nz); bar.addWidget(QLabel("Top")); bar.addWidget(self.sp_top)
        bar.addWidget(self.lbl_thr); bar.addWidget(self.sl_thr); bar.addStretch(1)
        b1 = QPushButton("Exporter CSV"); b2 = QPushButton("Exporter marqueurs"); b3 = QPushButton("Rapport PDF")
        b3.setObjectName("primary")
        for b in (b1, b2, b3):
            bar.addWidget(b)
        lay.addLayout(bar)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.pw = pg.PlotWidget()
        self.pw.getViewBox().invertY(True)
        self.pw.getViewBox().setMenuEnabled(False)
        self.pw.setLabel("bottom", "EI normalisé")
        self.pw.showGrid(x=True, y=False, alpha=0.2)
        self.pw.getAxis("left").setWidth(85)
        self.pw.setMouseEnabled(x=False, y=True)
        self.pw.hideButtons()
        split.addWidget(self.pw)

        right = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Canal", "Nd (s)", "Nd − N0 (s)", "EI"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        right.addWidget(self.table)

        w = QWidget(); wl = QVBoxLayout(w); wl.setContentsMargins(0, 0, 0, 0)
        self.pw_map = pg.PlotWidget()
        self.pw_map.getViewBox().invertY(True)
        self.pw_map.getViewBox().setMenuEnabled(False)
        self.pw_map.setMouseEnabled(x=False, y=False)
        self.pw_map.hideButtons()
        self.map_img = pg.ImageItem(); self.pw_map.addItem(self.map_img)
        self.lbl_hover = QLabel("Carte par électrode — survolez une case"); self.lbl_hover.setObjectName("muted")
        wl.addWidget(self.pw_map, 1); wl.addWidget(self.lbl_hover)
        right.addWidget(w)
        right.setSizes([340, 300])
        split.addWidget(right)
        split.setSizes([620, 520])
        lay.addWidget(split, 1)

        self.chk_nz.toggled.connect(self.refresh)
        self.sp_top.valueChanged.connect(self.refresh)
        self.sl_thr.valueChanged.connect(self.refresh)
        b1.clicked.connect(lambda: self.export("csv")); b2.clicked.connect(lambda: self.export("mrk"))
        b3.clicked.connect(self.export_pdf)
        self.pw_map.scene().sigMouseMoved.connect(self._hover)
        self.restyle()

    # ------------------------------------------------------------------ rendu
    def threshold(self):
        return self.sl_thr.value() / 100.0

    def refresh(self, *_):
        a = self.analysis
        if a.data is None or a.er is None:
            return
        reason = a.stale_reason()
        self.lbl_stale.setText({"busy": "⚠  Calcul en cours…",
                                "dirty": "⚠  Paramètres modifiés : ces résultats ne sont pas actualisés — "
                                         "cliquez sur « Calculer » dans l'onglet Analyse."}.get(reason, ""))
        self.rows = a.build_rows()
        thr = self.threshold()
        self.lbl_thr.setText(f"seuil {thr:.2f}")
        p = self.theme.pal

        # --- barres
        subset = [r for r in self.rows if r["EI_norm"] > 0] if self.chk_nz.isChecked() else list(self.rows)
        subset = (subset or self.rows)[: self.sp_top.value()]
        self.pw.clear()
        n = len(subset)
        vals = np.array([r["EI_norm"] for r in subset], float)
        if n:
            brushes = [pg.mkBrush(p["bar_hi"]) if v >= thr else pg.mkBrush(p["bar_lo"]) for v in vals]
            self.pw.addItem(pg.BarGraphItem(x0=0, y=np.arange(n), height=0.66, width=vals, brushes=brushes, pen=None))
            self.pw.addItem(pg.InfiniteLine(pos=thr, angle=90, pen=pg.mkPen(p["thresh"], style=Qt.PenStyle.DashLine, width=1.5)))
        self.pw.getAxis("left").setTicks([[(i, r["channel"]) for i, r in enumerate(subset)]])
        n0 = self.rows[0]["N0_s"] if self.rows else None
        style_plot(self.pw, p, title=f"Top {n} canaux" + (f"  (N0 = {n0:.2f} s)" if n0 is not None else ""))
        self.pw.setLimits(xMin=0, xMax=1.05, yMin=-0.6, yMax=max(0.6, n - 0.4), minYRange=min(3.0, max(1.0, n)),
                          maxYRange=max(1.2, n + 0.2))
        self.pw.setXRange(0, 1.05, padding=0); self.pw.setYRange(-0.6, max(0.6, n - 0.4), padding=0)

        # --- tableau
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            nd, ei = r["Nd_final_s"], r["EI_norm"]
            self.table.setItem(i, 0, QTableWidgetItem(r["channel"]))
            self.table.setItem(i, 1, NumItem("—" if nd is None else f"{nd:.2f}", nd if nd is not None else 1e18))
            rel = None if nd is None or r["N0_s"] is None else nd - r["N0_s"]
            self.table.setItem(i, 2, NumItem("—" if rel is None else f"{rel:.2f}", rel if rel is not None else 1e18))
            it = NumItem(f"{ei:.3f}", ei)
            if ei >= thr:
                it.setForeground(pg.mkBrush(p["bar_hi"]))
            self.table.setItem(i, 3, it)
        self.table.setSortingEnabled(True)
        self.table.sortItems(3, Qt.SortOrder.DescendingOrder)
        self._draw_shaft_map()

    def _draw_shaft_map(self):
        p = self.theme.pal
        cells = {}
        for r in self.rows:
            pc = parse_contact_name(r["channel"].split("-")[0])
            if pc:
                cells[(pc[0], pc[1])] = r
        self._cells = {}
        if not cells:
            self.map_img.hide()
            return
        shafts = sorted({k[0] for k in cells})
        cmax = max(k[1] for k in cells)
        rgba = np.zeros((cmax + 1, len(shafts), 4), np.uint8)
        cmap = pg.colormap.get(p["shaft_cmap"])
        for (sh, c), r in cells.items():
            row = shafts.index(sh)
            col = cmap.map(float(r["EI_norm"]), mode="byte")
            rgba[c, row] = (*col[:3], 255)
            self._cells[(c, row)] = r
        self.map_img.setImage(rgba, autoLevels=False)
        self.map_img.setRect(-0.5 + 0, -0.5, cmax + 1, len(shafts))
        self.map_img.show()
        self.pw_map.getAxis("left").setTicks([[(i, s) for i, s in enumerate(shafts)]])
        step = 1 if cmax <= 16 else 2
        self.pw_map.getAxis("bottom").setTicks([[(c, str(c)) for c in range(1, cmax + 1, step)]])
        self.pw_map.setXRange(0.5, cmax + 0.5, padding=0); self.pw_map.setYRange(-0.5, len(shafts) - 0.5, padding=0)
        style_plot(self.pw_map, p, title="Carte par électrode — EI normalisé (contact actif)")

    def _hover(self, pos):
        vb = self.pw_map.getViewBox()
        if not vb.sceneBoundingRect().contains(pos) or not self._cells:
            return
        pt = vb.mapSceneToView(pos)
        r = self._cells.get((int(round(pt.x())), int(round(pt.y()))))
        if r:
            nd = "—" if r["Nd_final_s"] is None else f"{r['Nd_final_s']:.2f} s"
            self.lbl_hover.setText(f"{r['channel']} · EI = {r['EI_norm']:.3f} · Nd = {nd}")

    # ------------------------------------------------------------------ exports
    def export(self, fmt):
        if not self.rows:
            QMessageBox.warning(self, "Attention", "Lancez d'abord le calcul.")
            return
        if fmt == "csv":
            fn, _ = QFileDialog.getSaveFileName(self, "Export CSV", "ei_results.csv", "CSV (*.csv)")
            if fn:
                with open(fn, "w", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=["channel", "Nd_auto_s", "Nd_final_s", "N0_s", "EI_norm"])
                    w.writeheader(); w.writerows(self.rows)
        else:
            fn, _ = QFileDialog.getSaveFileName(self, "Export marqueurs", "ei_markers.mrk", "Marqueurs (*.mrk *.tsv)")
            if fn:
                with open(fn, "w", newline="", encoding="utf-8") as f:
                    w = csv.writer(f, delimiter="\t")
                    w.writerow(["channel", "Nd_final_s", "EI_norm"])
                    for r in self.rows:
                        if r["Nd_final_s"] is not None:
                            w.writerow([r["channel"], f"{r['Nd_final_s']:.3f}", f"{r['EI_norm']:.4f}"])

    def export_pdf(self):
        if not self.rows:
            QMessageBox.warning(self, "Attention", "Lancez d'abord le calcul.")
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Rapport PDF", "rapport_EI.pdf", "PDF (*.pdf)")
        if not fn:
            return
        self.write_pdf(fn)

    def write_pdf(self, fn):
        a, m = self.analysis, self.meta
        pr = a.applied_params()
        thr = self.threshold()
        doc = QTextDocument()
        doc.addResource(QTextDocument.ResourceType.ImageResource, QUrl("bars.png"), self.pw.grab().toImage())
        doc.addResource(QTextDocument.ResourceType.ImageResource, QUrl("map.png"), self.pw_map.grab().toImage())
        top = "".join(
            f"<tr><td>{r['channel']}</td><td align='right'>{'—' if r['Nd_final_s'] is None else format(r['Nd_final_s'], '.2f')}</td>"
            f"<td align='right'><b>{r['EI_norm']:.3f}</b></td></tr>" for r in self.rows[:20])
        n0 = self.rows[0]["N0_s"]
        html = f"""
        <h2>Epileptogenicity Index — rapport d'analyse</h2>
        <p>Généré le {dt.datetime.now():%d/%m/%Y %H:%M} · fichier : <b>{os.path.basename(m.get('file', '—'))}</b>
        (nom de fichier uniquement — aucune donnée patient de l'en-tête EDF n'est reprise)</p>
        <p>Fenêtre analysée : {m.get('window', ['?', '?'])[0]:.1f} → {m.get('window', ['?', '?'])[1]:.1f} s ·
        montage : {'bipolaire' if m.get('bipolar') else 'monopolaire'} · notch : {m.get('notch_txt', '—')} ·
        N0 = {'—' if n0 is None else format(n0, '.2f') + ' s'}</p>
        <p>ER : {pr['mode']} · fenêtre {pr['win']} pts, pas {pr['step']} pts · HF {pr['hf'][0]}–{pr['hf'][1]} Hz ·
        LF {pr['lf'][0]}–{pr['lf'][1]} Hz · Page-Hinkley : ν = {pr['bias']}, λ = {pr['threshold']} ·
        τ = {pr['decay']} s · fenêtre EI = {pr['ei_win'] / a.fs:.1f} s · seuil de lecture {thr:.2f}</p>
        <p><img src="bars.png" width="520"></p>
        <p><img src="map.png" width="520"></p>
        <h3>20 canaux les plus épileptogènes</h3>
        <table border="1" cellspacing="0" cellpadding="3" width="60%">
        <tr><th>Canal</th><th>Nd (s)</th><th>EI</th></tr>{top}</table>
        <p><i>Outil de recherche — résultats non validés pour un usage diagnostique. Méthode : Bartolomei et al.,
        Brain 2008. Les Nd marqués manuellement ou exclus doivent être vérifiés par un clinicien.</i></p>"""
        doc.setHtml(html)
        w = QPdfWriter(fn)
        w.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        w.setResolution(110)
        (getattr(doc, "print_", None) or doc.print)(w)
        return fn

    def showEvent(self, ev):
        super().showEvent(ev)
        self.refresh()                       # toujours à jour à l'affichage

    def restyle(self):
        p = self.theme.pal
        self.lbl_stale.setStyleSheet(f"color:{p['warn']}; font-weight:600; padding:2px 4px;")
        style_plot(self.pw, p); style_plot(self.pw_map, p)
        self.refresh()
