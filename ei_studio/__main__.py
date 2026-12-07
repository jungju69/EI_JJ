import os
import sys

os.environ.setdefault("PYQTGRAPH_QT_LIB", "PyQt6")


def main():
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication
    import pyqtgraph as pg
    pg.setConfigOptions(antialias=False, useOpenGL=False)

    from .main_window import MainWindow
    from .theme import ThemeManager

    app = QApplication(sys.argv)
    app.setApplicationName("EI Studio")
    theme = ThemeManager(app)
    theme.apply()
    win = MainWindow(theme)
    win.show()
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".edf"):
        QTimer.singleShot(0, lambda: win.open_edf(sys.argv[1]))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
