"""Thèmes clair / sombre / auto (suit le système) pour Qt et pyqtgraph."""
from PyQt6.QtCore import QObject, QSettings, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication
import pyqtgraph as pg

PALETTES = {
    "dark": dict(
        bg="#12151a", panel="#1a1e25", panel2="#232935", text="#e6e9ef", muted="#8d95a5",
        grid="#3a4252", border="#2e3544", trace="#d5dbe8", trace_on_map="#f4f6fa",
        trace_bad="#5d6576", accent="#4c9aff", accent_text="#ffffff",
        good="#3ddc84", warn="#ffb020", bad="#ff5c5c",
        region=(76, 154, 255, 48), sel=(76, 154, 255, 80), region_pen="#6eb0ff", n0="#ffffff",
        bar_hi="#ff5c5c", bar_lo="#7b8494", thresh="#ff8a8a", auto_mark="#3ddc84", manual_mark="#ffb020",
        cmap="viridis", shaft_cmap="plasma",
    ),
    "light": dict(
        bg="#ffffff", panel="#f3f4f7", panel2="#e9ebf0", text="#1c2230", muted="#6a7283",
        grid="#c9cedb", border="#cfd4df", trace="#1b1f27", trace_on_map="#f4f6fa",
        trace_bad="#b5bac6", accent="#1f6feb", accent_text="#ffffff",
        good="#1a8f4a", warn="#d17c00", bad="#d62728",
        region=(33, 150, 243, 55), sel=(21, 101, 192, 70), region_pen="#1565c0", n0="#ffffff",
        bar_hi="#d62728", bar_lo="#8a909c", thresh="#d62728", auto_mark="#00c853", manual_mark="#ff9800",
        cmap="viridis", shaft_cmap="plasma",
    ),
}

QSS = """
QToolTip { background:@panel2@; color:@text@; border:1px solid @border@; padding:4px; }
QGroupBox { border:1px solid @border@; border-radius:7px; margin-top:12px; padding:10px 6px 6px 6px; font-weight:600; }
QGroupBox::title { subcontrol-origin: margin; left:10px; padding:0 5px; color:@muted@; }
QPushButton, QToolButton { background:@panel2@; border:1px solid @border@; border-radius:5px; padding:5px 10px; }
QPushButton:hover, QToolButton:hover { border-color:@accent@; }
QPushButton:checked, QToolButton:checked { background:@accent@; color:@accent_text@; border-color:@accent@; }
QPushButton:disabled, QToolButton:disabled { color:@muted@; }
QPushButton#primary { background:@accent@; color:@accent_text@; font-weight:600; border:none; padding:8px 16px; }
QPushButton#primary:disabled { background:@border@; color:@muted@; }
QPushButton#danger:checked { background:@bad@; border-color:@bad@; color:#ffffff; }
QPushButton#warn:checked { background:@warn@; border-color:@warn@; color:#1b1b1b; }
QTabWidget::pane { border:1px solid @border@; top:-1px; }
QTabBar::tab { padding:8px 18px; background:@panel@; border:1px solid @border@; border-bottom:none;
               margin-right:2px; border-top-left-radius:6px; border-top-right-radius:6px; color:@muted@; }
QTabBar::tab:selected { background:@panel2@; color:@text@; border-bottom:2px solid @accent@; }
QTabBar::tab:disabled { color:@border@; }
QScrollBar:vertical { background:@panel@; width:12px; margin:0; }
QScrollBar::handle:vertical { background:@border@; min-height:28px; border-radius:5px; margin:1px; }
QScrollBar::handle:vertical:hover { background:@muted@; }
QScrollBar:horizontal { background:@panel@; height:12px; margin:0; }
QScrollBar::handle:horizontal { background:@border@; min-width:28px; border-radius:5px; margin:1px; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QTableWidget { gridline-color:@border@; background:@bg@; alternate-background-color:@panel@; border:1px solid @border@; }
QHeaderView::section { background:@panel2@; color:@text@; padding:4px 6px; border:0; border-bottom:1px solid @border@; border-right:1px solid @border@; }
QProgressBar { border:1px solid @border@; border-radius:4px; text-align:center; background:@bg@; color:@text@; max-height:14px; }
QProgressBar::chunk { background:@accent@; border-radius:3px; }
QSlider::groove:horizontal { height:4px; background:@border@; border-radius:2px; }
QSlider::handle:horizontal { background:@accent@; width:14px; margin:-6px 0; border-radius:7px; }
QStatusBar { background:@panel@; border-top:1px solid @border@; }
QMenuBar { background:@panel@; } QMenuBar::item:selected { background:@panel2@; }
QMenu { background:@panel@; border:1px solid @border@; } QMenu::item:selected { background:@accent@; color:@accent_text@; }
QSplitter::handle { background:@border@; }
QLabel#muted { color:@muted@; }
QLabel#status { color:@text@; }
"""


class ThemeManager(QObject):
    """mode ∈ {'auto','dark','light'} ; émet `changed(resolved_name)`."""
    changed = pyqtSignal(str)

    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.settings = QSettings("EIStudio", "EIStudio")
        self.mode = str(self.settings.value("theme", "auto"))
        self.resolved = "dark"
        try:
            app.styleHints().colorSchemeChanged.connect(lambda *_: self.apply() if self.mode == "auto" else None)
        except AttributeError:
            pass

    @property
    def pal(self):
        return PALETTES[self.resolved]

    def _system_dark(self):
        try:
            return self.app.styleHints().colorScheme() == Qt.ColorScheme.Dark
        except AttributeError:
            return True

    def set_mode(self, mode):
        self.mode = mode
        self.settings.setValue("theme", mode)
        self.apply()

    def apply(self):
        self.resolved = ("dark" if self._system_dark() else "light") if self.mode == "auto" else self.mode
        p = self.pal
        self.app.setStyle("Fusion")
        pal = QPalette()
        c = QColor
        for role, key in [
            (QPalette.ColorRole.Window, "panel"), (QPalette.ColorRole.WindowText, "text"),
            (QPalette.ColorRole.Base, "bg"), (QPalette.ColorRole.AlternateBase, "panel"),
            (QPalette.ColorRole.Text, "text"), (QPalette.ColorRole.Button, "panel2"),
            (QPalette.ColorRole.ButtonText, "text"), (QPalette.ColorRole.Highlight, "accent"),
            (QPalette.ColorRole.HighlightedText, "accent_text"), (QPalette.ColorRole.ToolTipBase, "panel2"),
            (QPalette.ColorRole.ToolTipText, "text"), (QPalette.ColorRole.PlaceholderText, "muted"),
        ]:
            pal.setColor(role, c(p[key]))
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
            pal.setColor(QPalette.ColorGroup.Disabled, role, c(p["muted"]))
        self.app.setPalette(pal)
        qss = QSS
        for k, v in p.items():
            if isinstance(v, str):
                qss = qss.replace(f"@{k}@", v)
        self.app.setStyleSheet(qss)
        pg.setConfigOption("background", p["bg"])
        pg.setConfigOption("foreground", p["muted"])
        self.changed.emit(self.resolved)


def style_plot(pw, pal, title=None):
    """Applique la palette à un PlotWidget / PlotItem pyqtgraph."""
    if hasattr(pw, "setBackground"):
        pw.setBackground(pal["bg"])
    item = pw.getPlotItem() if hasattr(pw, "getPlotItem") else pw
    for name in ("left", "bottom", "top", "right"):
        ax = item.getAxis(name)
        ax.setPen(pg.mkPen(pal["muted"]))
        ax.setTextPen(pg.mkPen(pal["text"]))
    if title is not None:
        item.setTitle(title, color=pal["text"])
