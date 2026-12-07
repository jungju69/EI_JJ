"""Couche de tracés multi-canaux : un seul item par groupe (rapide), séparateurs NaN."""
import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt


def pack_traces(t, Y):
    """t: (n,) ; Y: (r, n) -> (x, y) concaténés avec NaN entre canaux (connect='finite')."""
    r, n = Y.shape
    X = np.empty((r, n + 1), np.float64)
    X[:, :n] = t
    X[:, n] = np.nan
    YY = np.empty((r, n + 1), np.float64)
    YY[:, :n] = Y
    YY[:, n] = np.nan
    return X.ravel(), YY.ravel()


class TraceLayer:
    def __init__(self, plot_widget, z=10):
        self.good = pg.PlotCurveItem(connect="finite")
        self.bad = pg.PlotCurveItem(connect="finite")
        for it in (self.good, self.bad):
            it.setZValue(z)
            plot_widget.addItem(it)
        self._good_color = "#ffffff"
        self._bad_color = "#777777"
        self.restyle()

    def restyle(self, good_color=None, bad_color=None, width=1.0):
        if good_color:
            self._good_color = good_color
        if bad_color:
            self._bad_color = bad_color
        self.good.setPen(pg.mkPen(self._good_color, width=width))
        self.bad.setPen(pg.mkPen(self._bad_color, width=1, style=Qt.PenStyle.DashLine))

    def set_data(self, t, Y, rows, bad_flags):
        """Y: (r, n) déjà positionné (valeur + index de ligne). bad_flags: (r,) bool."""
        bad_flags = np.asarray(bad_flags, bool)
        for item, sel in ((self.good, ~bad_flags), (self.bad, bad_flags)):
            if sel.any():
                x, y = pack_traces(t, Y[sel])
                item.setData(x, y, connect="finite")
            else:
                item.setData([], [])

    def clear(self):
        self.good.setData([], [])
        self.bad.setData([], [])
