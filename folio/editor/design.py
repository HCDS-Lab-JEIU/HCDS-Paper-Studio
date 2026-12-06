import re
from PySide6.QtCore import Qt, QRect, QSize, Signal
from PySide6.QtGui import (QIcon, QPixmap, QPainter, QColor, QFont, QSyntaxHighlighter,
                           QTextCharFormat, QTextFormat, QFontMetricsF)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QWidget, QPlainTextEdit, QTextEdit, QComboBox, QStyle,
                               QStyleOptionComboBox, QStylePainter)

PATHS = {
    "refresh":"M21 10A9 9 0 1 0 20 16 M21 4V10H15",
    "minus":"M5 12H19",
    "paperclip":"M15 8L8 15A2 2 0 0 0 11 18L19 10A4 4 0 0 0 13 4L5 12A6 6 0 0 0 14 21L21 14",
    "explorer":"M9 3H16L21 8V19H9Z M16 3V8H21 M5 7H3V22H16",
    "settings":"M10 2H14L14.6 4.5L17 5.5L19.3 4.2L21.3 7.7L19.5 9.5V14.5L21.3 16.3L19.3 19.8L17 18.5L14.6 19.5L14 22H10L9.4 19.5L7 18.5L4.7 19.8L2.7 16.3L4.5 14.5V9.5L2.7 7.7L4.7 4.2L7 5.5L9.4 4.5Z M15.5 12A3.5 3.5 0 1 1 8.5 12A3.5 3.5 0 1 1 15.5 12",
    "tex":"M3 8V5H21V8 M12 5V19 M8 19H16",
    "bib":"M4 4V20 M9 4V20 M14 5L20 20",
    "image":"M3 4H21V20H3Z M3 18L9 12L13 16L16 14L21 19 M16 9A1 1 0 1 1 14 9A1 1 0 1 1 16 9",
    "outline":"M8 4L6 20M18 4L16 20M4 9H21M3 15H20",
    "panel":"M3 4H21V20H3Z M10 4V20",
    "new":"M11 4H4V20H20V13 M10 14L11 10L19 2L22 5L14 13Z",
    "folder":"M3 19V5H10L12 7H21V19Z",
    "history":"M3 11A9 9 0 1 1 6 19 M3 5V11H9 M12 7V12L16 14",
    "plus":"M5 12H19M12 5V19",
    "down":"M6 9L12 15L18 9",
    "file":"M5 2H14L19 7V22H5Z M14 2V7H19 M9 12H15 M9 16H13",
    "code":"M8 6L2 12L8 18 M16 6L22 12L16 18 M14 4L10 20",
    "save":"M4 3H17L21 7V21H3V3Z M8 3V9H16V3 M8 21V14H16V21",
    "export":"M12 3V16M7 11L12 16L17 11 M4 16V21H20V16",
    "publish":"M12 16V2M7 7L12 2L17 7 M4 12V21H20V12",
    "graph":"M9 2H15V8H9Z M2 16H8V22H2Z M16 16H22V22H16Z M12 8V12M5 16V12H19V16",
    "ai":"M10 4Q11 12 18 13Q11 14 10 22Q9 14 2 13Q9 12 10 4Z M19 2V8 M16 5H22",
    "find":"M17 10A7 7 0 1 1 3 10A7 7 0 1 1 17 10 M15 15L21 21",
    "more":"M4 12H5M12 12H13M20 12H21",
    "help":"M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12 M9 9A3 3 0 1 1 14 11Q12 12 12 14 M12 17V17.3",
    "close":"M6 6L18 18M18 6L6 18",
    "git":"M6 5V17M6 15C6 10 18 15 18 8 M8 19A2 2 0 1 1 4 19A2 2 0 1 1 8 19 M21 5A3 3 0 1 1 15 5A3 3 0 1 1 21 5",
}


def icon(name, color="#536881"):
    if name == "logo":
        inner = ('<rect width="24" height="24" rx="6" fill="#2563eb"/>'
                 '<path fill="#fff" d="M5 5h4v14H5zM15 5h4v14h-4z"/>'
                 '<path fill="#98d9ff" d="M9 11.5l6-3v4l-6 3z"/>')
    else:
        inner = f'<path d="{PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    r = QSvgRenderer(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{inner}</svg>'.encode())
    pm = QPixmap(96,96)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    r.render(painter)
    painter.end()
    return QIcon(pm)


STYLE = """
QWidget#base, QWidget#pane {background:white}
QWidget#activity {background:#15243f}
QPushButton#activity {background:transparent;border:none;border-left:3px solid transparent;padding-right:3px}
QPushButton#activity:hover, QPushButton#activity:focus {background:#294060}
QPushButton#activity:checked {background:#223959;border-left:3px solid #78bdff}
QWidget#rail {background:#f6f8fc;border-right:1px solid #dce3ef}
QWidget#bar {background:white;border-bottom:1px solid #e0e6ef}
QWidget#sideHeader, QWidget#fileRow {background:#eef2f8;border-bottom:1px solid #dce3ef}
QWidget#status {background:#214fa0}
QLabel#state {color:white;font-size:12px}
QLabel#brand {font:700 16px 'Segoe UI';color:#172c4a}
QLabel#brandName {font:600 15px 'Segoe UI';color:#2563eb}
QLabel#title {font-size:16px;font-weight:600;color:#1c304e}
QLabel#section {color:#344765;font-size:12px;font-weight:600}
QLabel#muted {color:#5d6e86;font-size:12px}
QLabel#badge {color:#214bab;background:#e7efff;border-radius:5px;padding:1px 8px;font-size:12px}
QPushButton#nav, QPushButton#flat, QPushButton#outline, QPushButton#primary, QPushButton#accent {
    border:1px solid transparent; border-radius:6px; background:transparent; padding:5px 8px; color:#2c415e;
}
QPushButton#nav {text-align:left;padding:7px 10px}
QPushButton#outline {border-color:#d8e0ec;padding:7px 12px}
QPushButton#primary {background:#2563eb;color:white;padding:7px 16px;font-weight:600}
QPushButton#primary:hover {background:#174ebf}
QPushButton#accent {color:#2158cd}
QPushButton#review {color:#2158cd;background:#e8f1ff;padding:5px 9px;border-radius:5px}
QPushButton#review:hover {background:#d4e6ff}
QPushButton#review:disabled {background:#f3f6fa;color:#687990}
QPushButton#auto, QPushButton#modelStatus {border:none;background:transparent;color:white;padding:4px 9px;font-size:12px;border-radius:3px}
QPushButton#auto:checked {background:#396cc6}
QPushButton#auto:hover, QPushButton#modelStatus:hover {background:#4278d3}
QPushButton#tab {padding:0 12px;color:#4d607c;background:transparent;border:none;border-bottom:2px solid transparent}
QPushButton#tab:checked {color:#2158cd;border-bottom:2px solid #2563eb}
QPushButton#flat:hover,QPushButton#nav:hover,QPushButton#outline:hover,QPushButton#accent:hover,QPushButton#tab:hover {background:#e6edfa}
QTabBar#files::tab {background:#eef2f8;color:#50637e;padding:0 12px;height:37px;border-right:1px solid #dce3ef;border-top:2px solid transparent;border-bottom:1px solid #dce3ef}
QTabBar#files::tab:hover {background:#e4ebf7}
QPushButton#closeTab {background:transparent;border:none;border-radius:4px}
QPushButton#closeTab:hover {background:#d9e4f6}
QTabBar#files::tab:selected {background:white;color:#173253;border-top-color:#2563eb;border-bottom-color:white}
QMenu {background:white;color:#213451;border:1px solid #d8e0ec;padding:5px}
QMenu::item {padding:7px 24px;border-radius:5px}
QMenu::item:selected {background:#e7efff;color:#1949b0}
QTreeWidget#tree,QListWidget#sections {background:transparent;border:none;outline:0;color:#344765}
QTreeWidget#tree::item,QListWidget#sections::item {height:30px;padding:0 6px}
QTreeWidget#tree::item:hover,QListWidget#sections::item:hover {background:#e9eff8}
QTreeWidget#tree::item:selected,QListWidget#sections::item:selected {background:#dbe8ff;color:#184aaa}
QSplitter::handle {background:#e0e6ef}
QSplitter::handle:hover {background:#71a5ff}
QPlainTextEdit#source {background:white;color:#29384c;border:none;selection-background-color:#c5deff;selection-color:#142948}
QScrollBar:vertical {background:transparent;width:9px;margin:0}
QScrollBar::handle:vertical {background:#cad4e1;border-radius:4px;min-height:28px}
QScrollBar::handle:vertical:hover {background:#9fb1ca}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent}
"""


def mono(size):
    font = QFont("Cascadia Mono")
    font.setPixelSize(size)
    return font


class Combo(QComboBox):
    def __init__(self):
        super().__init__()
        self.chevron = icon("down", "#475569")
        self.setStyleSheet(
            "QComboBox{color:#334155;background:white;padding:5px 6px;"
            "border:1px solid #d4dce7;border-radius:5px}"
            "QComboBox:hover{border-color:#94a3b8}"
            "QComboBox:focus,QComboBox:on{border-color:#2563eb}"
            "QComboBox::drop-down{width:24px;border:none}"
            "QComboBox::down-arrow{image:none}"
            "QComboBox QAbstractItemView{color:#334155;background:white;"
            "selection-background-color:#e2edff;selection-color:#1e40af}"
        )

    def paintEvent(self, event):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        field = self.style().subControlRect(QStyle.CC_ComboBox, option,
                                            QStyle.SC_ComboBoxEditField, self)
        reserve = 0 if option.currentIcon.isNull() else option.iconSize.width() + 8
        width = max(0, field.width() - reserve)
        option.currentText = self.fontMetrics().elidedText(option.currentText, Qt.ElideRight, width)
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.CC_ComboBox, option)
        painter.drawControl(QStyle.CE_ComboBoxLabel, option)
        self.chevron.paint(painter, self.width()-21, (self.height()-16)//2, 16, 16)
        painter.end()


class Syntax(QSyntaxHighlighter):
    pattern = re.compile(r"(%.*)|(\\(?:[a-zA-Z@]+\*?|.))|(\$[^$]*\$)|([{}\[\]])|(@\w+)")
    def highlightBlock(self, line):
        colors = ["#808c85", "#6550ad", "#b45924", "#168477", "#6550ad"]
        offset = 0
        prev = 0
        for m in self.pattern.finditer(line):
            offset += len(line[prev:m.start()].encode("utf-16-le"))//2
            n = len(m[0].encode("utf-16-le"))//2
            self.setFormat(offset, n, QColor(colors[m.lastindex-1]))
            offset += n
            prev = m.end()


class Gutter(QWidget):
    def paintEvent(self, event):
        e = self.parent()
        p = QPainter(self)
        p.setFont(mono(max(11,e.font().pixelSize()-2)))
        b = e.firstVisibleBlock()
        y = e.blockBoundingGeometry(b).translated(e.contentOffset()).top()
        while b.isValid() and y < self.height():
            active = b == e.textCursor().block()
            p.setPen(QColor("#2563eb" if active else "#8392a5"))
            p.drawText(QRect(0,round(y),self.width()-3,e.fontMetrics().height()), Qt.AlignRight|Qt.AlignVCenter,str(b.blockNumber()+1))
            y += e.blockBoundingRect(b).height()
            b = b.next()


class Editor(QPlainTextEdit):
    paragraphClicked = Signal(int)

    def mouseDoubleClickEvent(self,event):
        pos=self.cursorForPosition(event.position().toPoint()).position()
        super().mouseDoubleClickEvent(event)
        if event.button()==Qt.LeftButton:
            self.paragraphClicked.emit(pos)

    def __init__(self):
        super().__init__()
        self.setObjectName("source")
        self.gutter = Gutter(self)
        self.setViewportMargins(49,0,0,0)
        self.setFont(mono(15))
        self.setTabStopDistance(QFontMetricsF(self.font()).horizontalAdvance(" ")*4)
        self.updateRequest.connect(lambda *_:self.gutter.update())
        self.cursorPositionChanged.connect(self.highlight)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.gutter.setGeometry(0,0,49,self.height())

    def highlight(self):
        sel = QTextEdit.ExtraSelection()
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        sel.format.setBackground(QColor("#f1f6ff"))
        sel.format.setProperty(QTextFormat.FullWidthSelection,True)
        self.setExtraSelections([sel] + (self.review.marks() if hasattr(self, "review") else []))
        self.gutter.update()
