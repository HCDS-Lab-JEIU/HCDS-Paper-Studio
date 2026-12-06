import re
from PySide6.QtCore import Qt, QRect, QSize, Signal
from PySide6.QtGui import (QIcon, QPixmap, QPainter, QColor, QFont, QSyntaxHighlighter,
                           QTextCharFormat, QTextFormat, QFontMetricsF)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget, QPlainTextEdit, QTextEdit

PATHS = {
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


def icon(name, color="#49534f"):
    if name == "logo":
        inner = ('<rect width="24" height="24" rx="6" fill="#087f72"/>'
                 '<path fill="#fff" d="M5 5h4v14H5zM15 5h4v14h-4z"/>'
                 '<path fill="#a9ece0" d="M9 11.5l6-3v4l-6 3z"/>')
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
QWidget#rail {background:#f6f6f4;border-right:1px solid #e6e7e4}
QWidget#bar {background:white;border-bottom:1px solid #e9eae8}
QWidget#foot {background:white;border-top:1px solid #e9eae8}
QWidget#tabs {background:#f1f2f1;border-radius:11px}
QLabel#brand {font:700 18px 'Segoe UI';color:#1a2725}
QLabel#brandName {font:600 12px 'Segoe UI';color:#087f72}
QLabel#title {font-size:17px;font-weight:600}
QLabel#muted {color:#727974;font-size:12px}
QLabel#badge {color:#087f72;background:#e5f4ef;border-radius:6px;padding:3px 7px;font-size:11px}
QPushButton#nav, QPushButton#flat, QPushButton#outline, QPushButton#primary, QPushButton#tab, QPushButton#accent {
    border:1px solid transparent; border-radius:9px; background:transparent; padding:6px 9px; color:#292f2e;
}
QPushButton#nav {text-align:left;padding:9px}
QPushButton#outline {border-color:#dedfdd;padding:8px 14px}
QPushButton#primary {background:#202927;color:white;padding:8px 15px}
QPushButton#primary:hover {background:#087f72}
QPushButton#accent {color:#087f72}
QPushButton#auto {border:1px solid #e5e7e5;background:#fafafa;color:#59635e;border-radius:9px;padding:5px 10px;font-size:12px}
QPushButton#auto:checked, QPushButton#auto:hover {background:#def3ec;color:#087f72;border-color:#c5e5dd}
QPushButton#tab {padding:6px 12px;color:#64706c}
QPushButton#tab:checked {color:#142925;background:white;border-color:#e3e6e4}
QPushButton#flat:hover,QPushButton#nav:hover,QPushButton#outline:hover,QPushButton#accent:hover,QPushButton#tab:hover:!checked {background:#e9ece9}
QMenu {background:white;border:1px solid #ddd;padding:6px}
QMenu::item {padding:7px 28px;border-radius:6px}
QMenu::item:selected {background:#def1eb;color:#00685d}
QTreeWidget#tree,QListWidget#sections {background:transparent;border:none;outline:0;color:#37413e}
QTreeWidget#tree::item,QListWidget#sections::item {height:34px;border-radius:8px;padding-left:5px}
QTreeWidget#tree::item:hover,QListWidget#sections::item:hover {background:#ededeb}
QTreeWidget#tree::item:selected,QListWidget#sections::item:selected {background:#dbefe9;color:#006b5e}
QSplitter::handle {background:#e9eae8}
QSplitter::handle:hover {background:#90c9bc}
QPlainTextEdit#source {background:white;color:#283434;border:none;selection-background-color:#b9e4db;selection-color:#1c3731}
QScrollBar:vertical {background:transparent;width:9px;margin:0}
QScrollBar::handle:vertical {background:#ccd2cf;border-radius:4px;min-height:28px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent}
"""


def mono(size):
    font = QFont("Cascadia Mono")
    font.setPixelSize(size)
    return font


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
            p.setPen(QColor("#087f72" if active else "#99a19f"))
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
        sel.format.setBackground(QColor("#f2f8f6"))
        sel.format.setProperty(QTextFormat.FullWidthSelection,True)
        self.setExtraSelections([sel] + (self.review.marks() if hasattr(self, "review") else []))
        self.gutter.update()
