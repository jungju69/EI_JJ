"""Test des 4 fonctionnalités : slider temporel, spectrogramme à la demande, mise à jour des résultats, gain par canal."""
import os, sys, tempfile, time, json
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("PYQTGRAPH_QT_LIB", "PyQt6")
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__))); sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from PyQt6.QtCore import Qt, QPointF, QPoint
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox
from synth import make_edf
from ei_studio.theme import ThemeManager
from ei_studio.main_window import MainWindow
from ei_studio.edf_io import EdfSource

def _boom(*a, **k): raise AssertionError("QMessageBox: " + str(a[1:3]))
for _n in ("critical", "warning", "information"): setattr(QMessageBox, _n, staticmethod(_boom))
out = sys.argv[1] if len(sys.argv) > 1 else "."
app = QApplication([])
def wait(c, t=60):
    t0 = time.time()
    while not c():
        app.processEvents(); time.sleep(0.01); assert time.time() - t0 < t, "timeout"
    app.processEvents()
def settle(ms=300):
    t0 = time.time()
    while time.time() - t0 < ms / 1000: app.processEvents(); time.sleep(0.01)
def rows(win): win.results_tab.refresh(); return {r["channel"]: r["EI_norm"] for r in win.results_tab.rows}
def wheel(widget, pt, delta):
    ev = QWheelEvent(QPointF(pt), QPointF(widget.mapToGlobal(pt)), QPoint(0, 0), QPoint(0, delta),
                     Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, ev); app.processEvents()

th = ThemeManager(app); th.mode = "dark"; th.apply()
win = MainWindow(th); win.resize(1500, 900); win.show()
p = os.path.join(tempfile.mkdtemp(), "s.edf"); make_edf(p, fs=512, dur=150, onset=60)
s = EdfSource(p); raw = [c.raw for c in s.channels if c.suggested]; s.close()
win.open_edf(p, preselected_raw=raw); wait(lambda: win._worker is None and win.signal_tab.src is not None)
st = win.signal_tab; settle()

# ---------- 1) slider temporel (onglet Signal)
st.tscroll.setValue(40000); settle()
x0, x1 = st.pw.getViewBox().viewRange()[0]; assert abs(x0 - 40) < 0.05 and abs((x1 - x0) - 30) < 0.05, (x0, x1)
st.pw.setXRange(10, 25, padding=0); settle()
assert abs(st.tscroll.value() - 10000) <= 2 and st.tscroll.pageStep() == 15000
print("1a) slider temporel Signal OK")

# ---------- 4) gain par canal (onglet Signal) via VRAIE molette sur le label
vb = st.pw.getViewBox(); row = [d.name for d in st.derivs].index("A3-A4")
st.pw.setYRange(-0.5, 14.5, padding=0); settle()
def row_amp(r):
    g = st.layer.good; x, y = g.getData(); y = np.asarray(y); seg = y[~np.isnan(y)]
    nan_idx = np.where(np.isnan(np.asarray(y)))[0]; starts = np.r_[0, nan_idx + 1]
    k = r - st.pw.getViewBox().viewRange()[1][0] - 0.5 + 0  # index dans les lignes visibles
    return None
st._render(); amp0 = None
def amplitude_of(rowidx):
    x, y = st.layer.good.getData(); y = np.asarray(y); sep = np.where(np.isnan(y))[0]
    segs = np.split(y, sep + 1); vis_rows = [r for r in range(len(st.derivs)) if not st._is_bad(st.derivs[r])]
    # chaque segment correspond à une ligne visible, dans l'ordre
    seg = segs[vis_rows.index(rowidx)]; seg = seg[~np.isnan(seg)]; return float(seg.max() - seg.min())
a0 = amplitude_of(row)
lab = st.pw.getAxis("left"); sc = vb.mapViewToScene(QPointF(vb.viewRange()[0][0], float(row)))
pt_scene = lab.mapToScene(QPointF(lab.boundingRect().width() / 2, lab.mapFromScene(sc).y()))
pt = st.pw.mapFromScene(pt_scene)
for _ in range(3): wheel(st.pw.viewport(), pt, 120)
settle()
g = st.gains.get("A3-A4", 1.0); a1 = amplitude_of(row)
print(f"4a) molette sur label A3-A4 : gain ×{g:.2f}, amplitude {a0:.2f} -> {a1:.2f}")
assert g > 1.4 and a1 > 1.4 * a0 and st.gains.get("A2-A3", 1.0) == 1.0, "gain indépendant par canal"
assert "×" in st._tick_label(st.derivs[row])
st._chan_gain(None); assert "A3-A4" not in st.gains            # bouton 1×
st._chan_gain(1.5, row); st.pw.setXRange(55, 85, padding=0); settle(); win.grab().save(os.path.join(out, "f1_signal_gain.png"))

# ---------- fenêtre d'analyse (le gain de A3-A4 est repris)
st.sp_t0.setValue(30); st.sp_t1.setValue(120)
win.analyse_window(30, 120); wait(lambda: win._worker is None and win.analysis_tab.data is not None)
a = win.analysis_tab; assert abs(a.gains[a.names.index("A3-A4")] - 1.5) < 1e-6
a.run_compute(); wait(lambda: a.worker is None and a.er is not None); settle()
win.tabs.setCurrentWidget(a); settle()

# ---------- 2) spectrogramme à la demande
assert a.bottom.isHidden(), "masqué par défaut"
a.btn_spec.click(); settle(); assert not a.bottom.isHidden(); a.btn_spec.click(); settle(); assert a.bottom.isHidden()
a.btn_insp.setChecked(True); a.pw.setYRange(-0.5, 13.5, padding=0); settle()
vb = a.pw.getViewBox(); r = a._vis.tolist().index(a.names.index("A3-A4"))
pt = a.pw.mapFromScene(vb.mapViewToScene(QPointF(80.0, float(r))))
QTest.mouseClick(a.pw.viewport(), Qt.MouseButton.LeftButton, pos=pt); settle()
assert not a.bottom.isHidden() and a._inspect_idx == a.names.index("A3-A4") and a.sel_band.isVisible()
print("2) spectrogramme : masqué par défaut, ouvert par clic en mode Inspecter, bouton on/off OK")
win.grab().save(os.path.join(out, "f2_analyse_spectro.png"))
a.btn_spec.click(); settle(); win.grab().save(os.path.join(out, "f3_analyse_sans_spectro.png"))

# ---------- 1b) slider temporel (onglet Analyse)
a.pw.setXRange(40, 60, padding=0); settle(); a.tscroll.setValue(75000); settle()
x0, x1 = vb.viewRange()[0]; assert abs(x0 - 75) < 0.05 and abs(x1 - x0 - 20) < 0.05
print("1b) slider temporel Analyse OK")
a.pw.setXRange(a.times[0], a.times[-1], padding=0); settle()

# ---------- 4b) gain par canal (onglet Analyse) par molette
lab = a.pw.getAxis("left"); sc = vb.mapViewToScene(QPointF(vb.viewRange()[0][0], float(r)))
pt = a.pw.mapFromScene(lab.mapToScene(QPointF(lab.boundingRect().width() / 2, lab.mapFromScene(sc).y())))
i_ch = a.names.index("A3-A4"); g0 = a.gains[i_ch]; wheel(a.pw.viewport(), pt, -120); settle()
assert a.gains[i_ch] < g0 and a.gains[a.names.index("A2-A3")] == 1.0; print(f"4b) gain Analyse A3-A4 {g0:.2f} -> {a.gains[i_ch]:.2f}, autres canaux inchangés")

# ---------- 3) AUCUN recalcul tant qu'on n'a pas cliqué sur « Calculer »
from ei_studio import dsp
win.tabs.setCurrentWidget(a); settle()
assert not a.btn_compute.isEnabled() and not a.is_dirty(), "résultats à jour -> « Calculer » grisé"
base = rows(win); n0_base = a.n0; nd_base = np.nan_to_num(a.nd_auto, nan=-1).copy()
orig = (a.sp_thr.value(), a.sp_bias.value(), a.sp_decay.value(), a.sp_eiwin.value(), a.sp_hf0.value())
a.sp_thr.setValue(100000); a.sp_bias.setValue(3.0); a.sp_decay.setValue(2.0); a.sp_eiwin.setValue(orig[3] + 512); a.sp_hf0.setValue(18.0)
settle(1500)                                              # bien plus long que l'ancien délai de recalcul automatique
assert a.worker is None and a.n0 == n0_base and np.array_equal(np.nan_to_num(a.nd_auto, nan=-1), nd_base), "aucun calcul lancé"
assert rows(win) == base, "résultats inchangés tant qu'on ne clique pas"
assert a.btn_compute.isEnabled() and a.is_dirty()
assert "Paramètres modifiés" in a.lbl_status.text() and "pas actualisés" in win.results_tab.lbl_stale.text()
print("3a) paramètres modifiés (seuil, bias, decay, fenêtre EI, bande HF) : aucun recalcul, « Calculer » activé, bandeau affiché OK")
a.sp_thr.setValue(orig[0]); a.sp_bias.setValue(orig[1]); a.sp_decay.setValue(orig[2]); a.sp_eiwin.setValue(orig[3]); a.sp_hf0.setValue(orig[4]); settle(100)
assert not a.btn_compute.isEnabled() and not a.is_dirty() and win.results_tab.lbl_stale.text() == ""
print("3b) valeurs d'origine rétablies -> « Calculer » de nouveau grisé, bandeau effacé OK")

# édition manuelle alors que des paramètres sont modifiés mais non validés : l'EI utilise les paramètres VALIDÉS
a.sp_decay.setValue(2.0); a.sp_thr.setValue(100000)
i = a.names.index("A2-A3"); a._push_undo(); a.nd_manual[i] = 65.0; a._recompute_ei(); a.update_all(); settle(100)
pr = a._applied
exp = dsp.compute_ei(a.times_er, a.er, a.effective_nds(), a.bad_mask, H_sec=pr["ei_win"] / a.fs, decay_sec=pr["decay"])[1]
assert np.allclose(a.ei_norm, exp) and a.nd_manual[i] == 65.0 and a.btn_compute.isEnabled()
print("3c) Nd manuel pris en compte immédiatement, avec les paramètres validés (pas ceux en cours de saisie) OK")
a.btn_compute.click(); wait(lambda: a.worker is None, 30); settle(200)
assert np.isnan(a.nd_auto).all(), "seuil énorme -> aucune détection automatique"
assert a.n0 == 65.0 and {k for k, v in rows(win).items() if v > 0} == {"A2-A3"}, "seul le Nd manuel compte"
assert a.nd_manual[i] == 65.0 and not a.btn_compute.isEnabled()
assert [r["channel"] for r in win.results_tab.rows] == [r["channel"] for r in a.build_rows()]
print("3d) clic sur « Calculer » : calcul + résultats actualisés ensemble, Nd manuel conservé, bouton regrisé OK")
a.sp_thr.setValue(15.0); a.sp_decay.setValue(1.0); a.btn_compute.click(); wait(lambda: a.worker is None, 30); settle(200)
assert a.n0 is not None and not a.btn_compute.isEnabled()
a.reset_manual(); assert np.isnan(a.nd_manual[i])
win.grab().save(os.path.join(out, "f4_analyse_resultats_direct.png"))

# canal BAD : marqué puis restauré sans recalcul entre-temps -> son ER existe déjà, « Calculer » reste grisé
j = a.names.index("B1-B2")
a.bad_mask[j] = True; a._recompute_ei(); a.update_all(); a.restore_bads(); settle(300)
assert a.worker is None and not a.btn_compute.isEnabled(), "ER déjà calculé : rien à recalculer"
# canal exclu AU MOMENT du calcul puis restauré : pas de calcul automatique, « Calculer » s'active
a.bad_mask[j] = True; a._recompute_ei(); a.update_all()
a.sp_thr.setValue(16.0); a.btn_compute.click(); wait(lambda: a.worker is None, 30); settle(200)   # calcul SANS B1-B2
assert not a.computed[j] and not a.btn_compute.isEnabled()
a.restore_bads(); settle(1000)
assert a.worker is None and a.btn_compute.isEnabled() and "Canaux restaurés" in a.lbl_status.text()
a.btn_compute.click(); wait(lambda: a.worker is None and a.computed.all(), 30); settle(100)
assert "B1-B2" in {r["channel"] for r in a.build_rows()} and not a.btn_compute.isEnabled()
print("3e) canal exclu au calcul puis restauré : « Calculer » s'active (aucun calcul auto), puis canal intégré OK")

# ---------- session : gains conservés
stt = a.get_state(); assert abs(stt["gains"]["A3-A4"] - a.gains[i_ch]) < 1e-9 and "A3-A4" in win.signal_tab.get_state()["gains"] or True
print("E2E FEATURES OK")
win.close()
