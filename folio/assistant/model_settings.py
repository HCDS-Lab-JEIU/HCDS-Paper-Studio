"""Local Codex choices. Never send paper or chat content to catalog queries."""
import json
import re
import tempfile

from PySide6.QtCore import QEvent, QProcess, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QSizePolicy, QVBoxLayout,
)

LEVELS = {
    "": "기본", "none": "None", "minimal": "Minimal", "low": "Low",
    "medium": "Medium", "high": "High", "xhigh": "XHigh", "max": "Max", "ultra": "Ultra",
}


def valid_model(value):
    return isinstance(value, str) and (not value or bool(re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,99}", value)))


def valid_effort(value):
    return isinstance(value, str) and value in LEVELS


def parse_catalog(raw):
    """Keep visible models and effort names only, never instructions or account data."""
    catalog = {}
    for row in json.loads(raw)["models"]:
        if not isinstance(row, dict) or row.get("visibility", "list") != "list":
            continue
        model = row.get("slug")
        if not model or not valid_model(model):
            continue
        levels = row.get("supported_reasoning_levels")
        if not isinstance(levels, list):
            continue
        efforts = [v.get("effort") if isinstance(v, dict) else v for v in levels]
        name = row.get("display_name")
        catalog[model] = (
            name[:80] if isinstance(name, str) and name.isprintable() and name else model,
            [v for v in LEVELS if v and v in efforts],
            row.get("default_reasoning_level"),
        )
    if not catalog:
        raise ValueError("No visible models")
    return catalog


class ModelPicker(QPushButton):
    changed = Signal()

    def __init__(self, settings, executable):
        super().__init__()
        self.settings = settings
        self.executable = executable
        self.catalog = {}
        self.origin = ""
        model = settings.value("codex/model", "") if settings is not None else ""
        effort = settings.value("codex/effort", "low") if settings is not None else "low"
        self.model = model if valid_model(model) else ""
        self.effort = effort if valid_effort(effort) else "low"
        self.setAccessibleName("Codex 모델과 추론 수준")
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setMinimumWidth(120)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("""
            QPushButton {color:#1e40af;background:#eff6ff;border:1px solid #d5e4fb;
                         font-size:12px;border-radius:5px;padding:5px 9px;}
            QPushButton:hover, QPushButton:focus {background:#dbeafe;border-color:#93b4ee}
        """)
        self.clicked.connect(self.open_picker)
        self._label()

    def values(self):
        return self.model, self.effort

    def summary(self):
        return (self.model or "기본 모델") + " · " + LEVELS[self.effort]

    def sizeHint(self):
        return QSize(min(280, self.fontMetrics().horizontalAdvance(self.summary())+50), 31)

    def _label(self):
        suffix = f" · {LEVELS[self.effort]}  ▾"
        metrics = self.fontMetrics()
        limit = max(25, self.width()-metrics.horizontalAdvance(suffix)-24)
        self.setText(metrics.elidedText(self.model or "기본 모델", Qt.ElideMiddle, limit)+suffix)
        self.setToolTip(f"Codex 모델 및 추론 수준 변경\n{self.summary()}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._label()

    def set_values(self, model, effort):
        if not valid_model(model) or not valid_effort(effort):
            raise ValueError("잘못된 모델 이름 또는 추론 수준입니다.")
        if effort and model in self.catalog and effort not in self.catalog[model][1]:
            raise ValueError("이 모델의 추론 수준을 확인하세요.")
        if (model, effort) != self.values():
            self.model, self.effort = model, effort
            if self.settings is not None:
                self.settings.setValue("codex/model", model)
                self.settings.setValue("codex/effort", effort)
                self.settings.sync()
            self._label()
            self.updateGeometry()
            self.changed.emit()

    def open_picker(self):
        dialog = ModelDialog(self)
        if dialog.exec() == QDialog.Accepted:
            self.set_values(dialog.model, dialog.effort)
        dialog.deleteLater()


STYLE = """
QDialog {background:#ffffff}
QLabel {color:#25324a; font-weight:600}
QLabel#hint {font-size:12px; color:#53657f; font-weight:400}
QLabel#section {font-size:13px; color:#24334d}
QPushButton {color:#31405a;background:white;border:1px solid #d8dfeb;
             border-radius:5px;padding:6px 14px}
QPushButton:focus,QPushButton:hover {color:#1646ae;border-color:#709cf4;background:#edf4ff}
QPushButton#refresh {color:#215dcc;border:none;font-size:12px;padding:3px 6px}
QPushButton#effort {font-size:12px;padding:7px 2px;background:#f6f8fc}
QPushButton#effort:checked,QPushButton#save {background:#245ed7;color:white;border:1px solid #245ed7}
QPushButton#save:hover {background:#174dbb}
QPushButton:disabled,QPushButton#save:disabled {color:#77869c;background:#edf1f6;border:none}
QLineEdit {background:#f8fafc;border:1px solid #cbd5e1;border-radius:5px;padding:9px 10px;color:#172742}
QLineEdit:focus {background:white;border-color:#2563eb}
QListWidget {outline:none;background:white;color:#223049;border:1px solid #dfe5ee;border-radius:5px;padding:4px}
QListWidget::item {height:31px;border-radius:3px;padding-left:10px}
QListWidget::item:hover {background:#f1f5fa}
QListWidget::item:selected {color:#174ca9;background:#e5efff;border-left:3px solid #2864ce}
"""


def hint():
    label = QLabel()
    label.setObjectName("hint")
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    return label


class ModelDialog(QDialog):
    def __init__(self, picker):
        super().__init__(picker.window())
        self.picker = picker
        self.model, self.effort = picker.values()
        self.process = None
        self.setWindowTitle("Codex 설정")
        self.setStyleSheet(STYLE)
        self.resize(558, 490)
        box = QVBoxLayout(self)
        box.setContentsMargins(20,16,20,16)
        box.setSpacing(9)
        header = QHBoxLayout()
        header.addWidget(QLabel("모델 선택"))
        header.addStretch()
        self.refresh = QPushButton("목록 새로고침")
        self.refresh.setAutoDefault(False)
        self.refresh.setObjectName("refresh")
        self.refresh.setToolTip("Codex CLI에 최신 목록 요청 · 네트워크 사용 가능")
        self.refresh.clicked.connect(lambda: self.fetch(False))
        header.addWidget(self.refresh)
        box.addLayout(header)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("모델 검색 또는 ID 직접 입력")
        self.search.setAccessibleName("모델 검색 또는 ID 직접 입력")
        self.search.installEventFilter(self)
        box.addWidget(self.search)
        self.models = QListWidget()
        self.models.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.models.setMinimumHeight(122)
        self.models.setAccessibleName("Codex 모델")
        box.addWidget(self.models,1)
        self.status = hint()
        box.addWidget(self.status)
        box.addSpacing(4)
        box.addWidget(QLabel("추론 수준"))
        row = QHBoxLayout()
        row.setSpacing(4)
        self.group = QButtonGroup(self)
        self.levels = {}
        for effort,title in LEVELS.items():
            b = QPushButton(title)
            b.setObjectName("effort")
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _, v=effort: self.choose(v))
            self.levels[effort] = b
            self.group.addButton(b)
            row.addWidget(b,1)
        box.addLayout(row)
        self.explain = hint()
        box.addWidget(self.explain)
        box.addSpacing(9)
        actions = QHBoxLayout()
        note = hint()
        note.setText("다음 AI 요청부터 적용됩니다.")
        actions.addWidget(note,1)
        cancel = QPushButton("취소")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.save = QPushButton("적용")
        self.save.setObjectName("save")
        self.save.setDefault(True)
        self.save.clicked.connect(self.accept)
        actions.addWidget(self.save)
        box.addLayout(actions)
        self.search.textChanged.connect(self.populate)
        self.models.currentItemChanged.connect(self.select_model)
        # All levels are visible on the manual-ID row. Leave space even if
        # the initial selection only offers a subset, including at larger fonts.
        self.setMinimumWidth(max(482, box.minimumSize().width()))
        self.populate()
        self.search.setFocus()
        if picker.catalog:
            self.status.setText(picker.origin)
        else:
            self.fetch(True)

    def eventFilter(self, obj, event):
        if obj is self.search and event.type()==QEvent.KeyPress and event.key() in (Qt.Key_Up, Qt.Key_Down):
            self.models.keyPressEvent(event)
            return True
        return super().eventFilter(obj,event)

    def populate(self):
        query = self.search.text().strip()
        items = {"":"Codex 기본 모델"}
        items.update({key:entry[0] for key,entry in self.picker.catalog.items()})
        if self.picker.model:
            items.setdefault(self.picker.model, self.picker.model+"  ·  직접 입력")
        matches = {k:v for k,v in items.items() if query.casefold() in (v+" "+k).casefold()}
        exact = next((k for k in matches if k.casefold()==query.casefold()),None)
        if query and exact is None and valid_model(query):
            matches[query]=query+"  ·  ID 직접 사용"
        self.models.blockSignals(True)
        self.models.clear()
        for key,title in matches.items():
            item=QListWidgetItem(title)
            item.setData(Qt.UserRole,key)
            item.setToolTip(key or "Codex CLI가 모델을 선택합니다.")
            self.models.addItem(item)
        wanted = exact if query and exact is not None else self.model
        index = list(matches).index(wanted) if wanted in matches else 0
        self.models.setCurrentRow(index)
        self.models.blockSignals(False)
        self.select_model(self.models.currentItem())

    def select_model(self,item):
        self.save.setEnabled(item is not None)
        if not item:
            self.explain.setText("검색어를 바꾸거나 유효한 모델 ID를 입력하세요.")
            for b in self.levels.values():
                b.hide()
            return
        self.model = item.data(Qt.UserRole)
        info = self.picker.catalog.get(self.model)
        allowed = ["",*info[1]] if info else LEVELS
        for effort,b in self.levels.items():
            b.setVisible(effort in allowed)
        reset = self.effort not in allowed
        self.choose("" if reset else self.effort)
        if reset:
            self.explain.setText("이 모델이 이전 수준을 지원하지 않아 기본을 선택했습니다.")

    def choose(self,effort):
        self.effort = effort
        self.levels[effort].setChecked(True)
        info = self.picker.catalog.get(self.model)
        if not effort:
            msg="모델의 기본 추론 수준을 사용합니다. Codex 개인 설정은 적용되지 않습니다."
        elif info:
            default=LEVELS[info[2]] if valid_effort(info[2]) else "모델 지정"
            msg=f"모델 기본값은 {default}입니다. 추론 수준을 높이면 응답 시간이 길어질 수 있습니다."
        else:
            msg="지원 수준은 모델마다 다릅니다. 확실하지 않으면 ‘기본’을 선택하세요."
        self.explain.setText(msg)

    def fetch(self, bundled):
        if self.process is not None:
            return
        try:
            exe = self.picker.executable()
        except (OSError, ValueError):
            self.status.setText("Codex CLI를 찾지 못했습니다. 모델 ID를 직접 입력할 수 있습니다.")
            return
        self.refresh.setEnabled(False)
        self.status.setText("모델 목록을 불러오는 중…")
        p=self.process=QProcess(self)
        p.setStandardErrorFile(QProcess.nullDevice())
        p.setWorkingDirectory(tempfile.gettempdir())
        p.finished.connect(lambda code,_: self.loaded(p,code,bundled))
        p.errorOccurred.connect(lambda _: self.loaded(p,1,bundled))
        timer=QTimer(p)
        timer.setSingleShot(True)
        timer.timeout.connect(p.kill)
        timer.start(20000)
        p.start(str(exe),["debug","models"]+(["--bundled"] if bundled else []))

    def loaded(self,p,code,bundled):
        if p is not self.process:
            return
        self.process=None
        self.refresh.setEnabled(True)
        raw=bytes(p.readAllStandardOutput())
        p.deleteLater()
        try:
            if code:
                raise ValueError()
            self.picker.catalog=parse_catalog(raw)
        except (ValueError,KeyError,TypeError):
            self.status.setText("목록을 가져오지 못했습니다. 모델 ID를 직접 입력할 수 있습니다.")
            return
        origin="CLI 내장 목록" if bundled else "CLI 조회 목록"
        self.picker.origin=f"{origin} · 계정에 따라 사용 가능한 모델이 달라집니다."
        self.status.setText(self.picker.origin)
        self.populate()

    def done(self,result):
        p,self.process=self.process,None
        if p:
            p.kill()
            p.waitForFinished(500)
            p.deleteLater()
        super().done(result)
