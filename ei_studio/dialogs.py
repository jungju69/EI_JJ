from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                             QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)


class ChannelSelectDialog(QDialog):
    """Confirmation des canaux SEEG détectés (évite les faux positifs : scalp, ECG, doublons…)."""

    def __init__(self, infos, preselected_raw=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Sélection des canaux SEEG")
        self.resize(720, 560)
        self.infos = infos
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Cochez les canaux à analyser. Les lignes proposées automatiquement suivent le motif "
                             "« électrode + contact » (≥ 3 contacts, même fréquence, sans doublon)."))
        self.table = QTableWidget(len(infos), 4)
        self.table.setHorizontalHeaderLabels(["", "Label EDF", "Nom retenu", "Remarque"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for r, c in enumerate(infos):
            chk = QTableWidgetItem()
            on = (c.raw in preselected_raw) if preselected_raw is not None else c.suggested
            chk.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(r, 0, chk)
            for col, txt in ((1, c.raw), (2, c.name), (3, c.note)):
                it = QTableWidgetItem(txt)
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(r, col, it)
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        for label, fn in (("Proposition auto", lambda: self._set(lambda c: c.suggested)),
                          ("Tout cocher", lambda: self._set(lambda c: True)),
                          ("Tout décocher", lambda: self._set(lambda c: False))):
            b = QPushButton(label); b.clicked.connect(fn); row.addWidget(b)
        row.addStretch()
        self.lbl = QLabel(); self.lbl.setObjectName("muted"); row.addWidget(self.lbl)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._ok); bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.table.itemChanged.connect(self._count)
        self._count()

    def _set(self, pred):
        self.table.blockSignals(True)
        for r, c in enumerate(self.infos):
            self.table.item(r, 0).setCheckState(Qt.CheckState.Checked if pred(c) else Qt.CheckState.Unchecked)
        self.table.blockSignals(False)
        self._count()

    def _count(self, *_):
        n = len(self.selected())
        self.lbl.setText(f"{n} / {len(self.infos)} canaux sélectionnés")

    def selected(self):
        return [c for r, c in enumerate(self.infos) if self.table.item(r, 0).checkState() == Qt.CheckState.Checked]

    def _ok(self):
        sel = self.selected()
        if not sel:
            QMessageBox.warning(self, "Sélection vide", "Sélectionnez au moins un canal.")
            return
        names = [c.name for c in sel]
        if len(set(names)) != len(names):
            QMessageBox.warning(self, "Doublons", "Deux canaux cochés ont le même nom retenu.")
            return
        if len({round(c.fs, 3) for c in sel}) > 1:
            QMessageBox.warning(self, "Fréquences différentes", "Tous les canaux doivent avoir la même fréquence d'échantillonnage.")
            return
        self.accept()
