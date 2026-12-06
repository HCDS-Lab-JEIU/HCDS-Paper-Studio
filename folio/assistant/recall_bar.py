"""Preview the earlier images Codex will receive and manage per-chat permissions."""
import sqlite3
import re

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

from folio.assistant.chat_images import MAX_FILES
from folio.assistant.image_context import all_images, propose


def icon(image):
    pixmap = QPixmap()
    pixmap.loadFromData(image["thumb"], "PNG")
    return QIcon(pixmap)


class RecallBar(QWidget):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.enabled = False
        self.excluded = set()
        self.selected = []
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.settings = QPushButton()
        self.settings.setFixedSize(102, 54)
        self.settings.setStyleSheet(
            "QPushButton{font-size:12px;color:#1e40af;background:#eff6ff;"
            "padding:0;border:1px solid #bfdbfe;border-radius:6px}"
            "QPushButton:hover{background:#dbeafe}QPushButton:focus{border-color:#2563eb}"
        )
        self.settings.setToolTip("이 대화에서 자동으로 보낼 그림 설정")
        self.settings.clicked.connect(self.configure)
        row.addWidget(self.settings)
        self.tiles = []
        for index in range(MAX_FILES):
            tile = QToolButton()
            tile.setFixedSize(47, 54)
            tile.setIconSize(QSize(39, 26))
            tile.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            tile.setStyleSheet(
                "QToolButton{border:1px solid #cbd5e1;background:white;"
                "border-radius:6px;font-size:11px;color:#334155;padding:0}"
                "QToolButton:hover,QToolButton:focus{border-color:#2563eb}"
            )
            tile.clicked.connect(lambda _, i=index: self.show_image(i))
            tile.hide()
            row.addWidget(tile)
            self.tiles.append(tile)
        row.addStretch()
        self.hide()

    def load(self, enabled, excluded):
        self.enabled = bool(enabled)
        self.excluded = set(excluded)
        self.refresh()

    def refresh(self):
        panel = self.panel
        rows = panel.threads.rows
        has_images = any(r["role"] == "user" and r["images"] for r in rows)
        self.setVisible(has_images)
        targets = panel.paper.targets() if hasattr(panel,"paper") else []
        text = panel.compose.toPlainText()
        hashes = re.findall(r"(?<!\w)#\s*(\d+)",text) if targets else []
        if targets:
            text=" ".join("#"+n for n in hashes)
        selected = (propose(rows,text,panel.tray.images+[{}]*len(targets),self.excluded)
                    if has_images and self.enabled and (not targets or hashes) else [])
        if targets:
            selected=[im for im in selected if str(im["number"]) in hashes]
        state = f"{len(selected)}장 함께 전송" if selected else "전송 없음"
        if not self.enabled:
            state = "자동 전송 꺼짐"
        self.settings.setText(f"이전 그림  ∨\n{state}")
        if self.selected == selected:
            return
        self.selected = selected
        for index, tile in enumerate(self.tiles):
            tile.setVisible(index < len(selected))
            if index < len(selected):
                image = selected[index]
                tile.setIcon(icon(image))
                tile.setText(f'#{image["number"]}')
                tile.setToolTip(f'#{image["number"]} · {image["name"]}\n다음 질문과 함께 전송 · 크게 보기')

    def show_image(self, index):
        if index < len(self.selected):
            self.panel.threads.detail(QUrl(f'folio:img/{self.selected[index]["id"]}'))

    def configure(self):
        threads = self.panel.threads
        session = threads.session
        if session is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("이전 그림 설정")
        dialog.resize(460, 420)
        box = QVBoxLayout(dialog)
        box.setContentsMargins(18, 18, 18, 18)
        box.setSpacing(12)
        auto = QCheckBox("이전 그림을 질문과 함께 Codex에 자동 전송")
        auto.setChecked(self.enabled)
        box.addWidget(auto)
        note = QLabel("체크한 그림 중 번호(#1)나 파일명으로 언급한 그림과 최근 그림을 우선합니다. "
                      f"새 첨부를 포함해 최대 {MAX_FILES}장까지 보냅니다. "
                      "이 설정은 앱을 다시 열어도 이 대화에만 적용됩니다.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#475569")
        box.addWidget(note)
        images = QListWidget()
        images.setIconSize(QSize(58, 44))
        images.setTextElideMode(Qt.ElideMiddle)
        images.setEnabled(self.enabled)
        auto.toggled.connect(images.setEnabled)
        box.addWidget(images)
        for im in reversed(all_images(threads.rows)):
            item = QListWidgetItem(icon(im), f'#{im["number"]}  {im["name"]}', images)
            item.setCheckState(Qt.Unchecked if im["id"] in self.excluded else Qt.Checked)
            item.setData(Qt.UserRole, im["id"])
            item.setToolTip(item.text())
        actions = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        actions.button(QDialogButtonBox.Save).setText("저장")
        actions.button(QDialogButtonBox.Cancel).setText("취소")
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        box.addWidget(actions)
        try:
            if dialog.exec() != QDialog.Accepted or threads.session != session:
                return
            # Another window may have excluded a newer image this list doesn't show.
            latest = threads.store.recall_settings(session)
            if latest != (self.enabled, self.excluded):
                self.load(*latest)
                QMessageBox.warning(self, "이전 그림 설정", "다른 창에서 설정이 바뀌었습니다. 다시 확인해 주세요.")
                return
            excluded = set(self.excluded)
            for i in range(images.count()):
                item = images.item(i)
                if item.checkState() == Qt.Unchecked:
                    excluded.add(item.data(Qt.UserRole))
                else:
                    excluded.discard(item.data(Qt.UserRole))
            threads.store.set_recall_settings(session, auto.isChecked(), excluded)
            self.load(auto.isChecked(), excluded)
        except (sqlite3.Error, OSError, ValueError, KeyError) as exc:
            QMessageBox.warning(self, "이전 그림 설정", "설정을 저장하지 못했습니다.\n" + str(exc))
        finally:
            dialog.deleteLater()
