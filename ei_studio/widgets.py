"""Widgets réutilisables : slider temporel synchronisé avec un tracé, axe à gain par canal."""
import pyqtgraph as pg
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QScrollBar, QWidget


class TimeScroll(QScrollBar):
    """Barre de défilement horizontale liée à l'axe X d'un PlotWidget (pas besoin de zoomer pour se déplacer)."""

    def __init__(self, plot_widget):
        super().__init__(Qt.Orientation.Horizontal)
        self.vb = plot_widget.getViewBox()
        self.t_min, self.t_max = 0.0, 1.0
        self._guard = False
        self.setToolTip("Défilement dans le temps (glisser, clic dans la barre, flèches du clavier)")
        self.vb.sigXRangeChanged.connect(self._sync)
        self.valueChanged.connect(self._moved)

    def set_limits(self, t_min, t_max):
        self.t_min, self.t_max = float(t_min), float(t_max)
        self._sync()

    def _sync(self, *_):
        x0, x1 = self.vb.viewRange()[0]
        span = max(1e-3, x1 - x0)
        lo = int(round(self.t_min * 1000))
        hi = max(lo, int(round((self.t_max - span) * 1000)))
        self._guard = True
        self.setRange(lo, hi)
        self.setPageStep(max(1, int(span * 1000)))
        self.setSingleStep(max(1, int(span * 100)))
        self.setValue(int(round(x0 * 1000)))
        self._guard = False

    def _moved(self, v):
        if self._guard:
            return
        x0, x1 = self.vb.viewRange()[0]
        span = x1 - x0
        self.vb.setXRange(v / 1000.0, v / 1000.0 + span, padding=0)


def time_row(scroll, left_width, right_width):
    """Place la barre temporelle sous le tracé, alignée sur la zone de signal."""
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    lay.addSpacing(left_width + 2)
    lay.addWidget(scroll, 1)
    lay.addSpacing(right_width + 6)
    return w


class GainAxis(pg.AxisItem):
    """Axe gauche : la molette sur un label règle le gain de CE canal (callback(row, delta))."""

    def __init__(self, callback, *args, **kwargs):
        super().__init__("left", *args, **kwargs)
        self._cb = callback

    def wheelEvent(self, ev):
        vb = self.linkedView()
        if vb is None or self._cb is None:
            return super().wheelEvent(ev)
        pos = vb.mapSceneToView(self.mapToScene(ev.pos()))
        try:
            delta = ev.delta()
        except AttributeError:
            delta = ev.angleDelta().y()
        if delta:
            self._cb(int(round(pos.y())), delta)
        ev.accept()
