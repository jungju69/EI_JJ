"""Test bout-en-bout hors-écran + captures. Usage : QT_QPA_PLATFORM=offscreen python tests/e2e_offscreen.py [dossier_captures]"""
import os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("PYQTGRAPH_QT_LIB", "PyQt6")
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__))); sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from PyQt6.QtCore import Qt, QPointF
from PyQt6.QtWidgets import QApplication
from synth import make_edf
from ei_studio.theme import ThemeManager
from ei_studio.main_window import MainWindow
from PyQt6.QtWidgets import QMessageBox
def _boom(*a, **k): raise AssertionError('QMessageBox: ' + str(a[1:3]))
for _n in ('critical', 'warning', 'information'): setattr(QMessageBox, _n, staticmethod(_boom))

out = sys.argv[1] if len(sys.argv) > 1 else "."
app = QApplication([])
def wait(cond, t=60):
    t0 = time.time()
    while not cond():
        app.processEvents(); time.sleep(0.01)
        assert time.time() - t0 < t, "timeout"
    app.processEvents()
def shot(w, name): w.grab().save(os.path.join(out, name))

theme = ThemeManager(app); theme.mode = "dark"; theme.apply()
win = MainWindow(theme); win.resize(1500, 900); win.show()
d = tempfile.mkdtemp(); p = os.path.join(d, "synthetic.edf"); make_edf(p, fs=512, dur=150, onset=60)

from ei_studio.edf_io import EdfSource
_s = EdfSource(p); _raw = [c.raw for c in _s.channels if c.suggested]; _s.close()
win.open_edf(p, preselected_raw=_raw)
wait(lambda: win._worker is None and win.signal_tab.src is not None)
st = win.signal_tab
assert st.src.annotations and len(st.derivs) > 10
app.processEvents(); shot(win, "1_signal_overview.png")

st.pw.setXRange(55, 85, padding=0); wait(lambda: not st._timer.isActive()); app.processEvents(); shot(win, "2_signal_zoom.png")
st.btn_bad.setChecked(False); st.bads.add("B5-B6"); st._update_ticks(); st._render()
st.sp_t0.setValue(30); st.sp_t1.setValue(120)
win.analyse_window(30, 120); wait(lambda: win._worker is None and win.analysis_tab.data is not None)
a = win.analysis_tab; assert a.data.shape[1] == 90 * 512 and "B5-B6" not in a.names
a.run_compute(); wait(lambda: a.worker is None and a.er is not None)
nd = a.effective_nds(); names = a.names
print("N0 =", a.n0, " détectés:", int(np.sum(~np.isnan(nd))), "/", len(names))
top = a.build_rows()[:5]; print("Top5:", [(r['channel'], round(r['EI_norm'], 2)) for r in top])
assert top[0]['channel'].startswith("A") and a.n0 is not None and abs(a.n0 - 60) < 6
a._inspect_idx = names.index(top[0]['channel']); a._update_inspector(); app.processEvents()
win.tabs.setCurrentWidget(a); app.processEvents(); shot(win, "3_analysis_dark.png")

# édition manuelle + undo
i = names.index("A1-A2"); before = a.n0
a._push_undo(); a.nd_manual[i] = 70.0; a._recompute_ei(); a.update_all()
a.undo(); assert np.isnan(a.nd_manual[i]) and a.n0 == before

win.tabs.setCurrentWidget(win.results_tab); app.processEvents(); win.results_tab.refresh(); app.processEvents(); shot(win, "4_results_dark.png")
win.results_tab.write_pdf(os.path.join(out, "rapport_test.pdf"))

# session aller-retour
import json
sess = dict(version=1, edf=p, selected_raw=[c.raw for c in st.src.selected], signal=st.get_state(), analysis=a.get_state())
sess["signal"]["window"] = [30, 120]
open(os.path.join(d, "s.json"), "w").write(json.dumps(sess))

theme.set_mode("light"); app.processEvents()
win.tabs.setCurrentWidget(a); app.processEvents(); shot(win, "5_analysis_light.png")
win.tabs.setCurrentWidget(win.results_tab); app.processEvents(); shot(win, "6_results_light.png")
win.tabs.setCurrentWidget(st); app.processEvents(); shot(win, "7_signal_light.png")

n0_ref = a.n0
a.er = None; a.n0 = None
win.open_edf(p, preselected_raw=sess["selected_raw"], session=json.load(open(os.path.join(d, "s.json"))))
wait(lambda: win._worker is None and win.analysis_tab.er is not None and win.analysis_tab.worker is None, 90)
assert abs(win.analysis_tab.n0 - n0_ref) < 1e-6 and "B5-B6" not in win.analysis_tab.names; print("session restaurée OK")
win.close()
print("E2E OK")
