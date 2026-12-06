"""Local, bounded image attachments for the chat composer."""
from pathlib import Path

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QSize, Qt, Signal
from PySide6.QtGui import QColorSpace, QIcon, QImage, QImageReader, QKeySequence, QPainter, QPixmap
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)


MAX_FILES = 4
MAX_FILE = 24 * 1024**2
MAX_TOTAL = 32 * 1024**2
MAX_PIXELS = 32_000_000
EDGE = 2048
FORMATS = {".png": b"png", ".jpg": b"jpeg", ".jpeg": b"jpeg", ".webp": b"webp"}


def _size(size):
    if size.isEmpty():
        raise ValueError("이미지를 읽을 수 없습니다.")
    if size.width() * size.height() > MAX_PIXELS:
        raise ValueError("이미지는 3,200만 화소 이하여야 합니다.")


def _png(image):
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if not image.save(buf, "PNG"):
        raise ValueError("이미지를 PNG로 변환하지 못했습니다.")
    return bytes(buf.data())


def normalize(image, name):
    _size(image.size())
    if image.width() > EDGE or image.height() > EDGE:
        image = image.scaled(EDGE, EDGE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if image.colorSpace().isValid():
        image = image.convertedToColorSpace(QColorSpace(QColorSpace.SRgb))
    # Drawing into a new canvas drops source metadata and hidden RGB channels.
    clean = QImage(image.size(), QImage.Format_RGB32)
    if clean.isNull():
        raise ValueError("이미지 크기를 줄여 다시 시도하세요.")
    clean.fill(Qt.white)
    painter = QPainter(clean)
    painter.drawImage(clean.rect(), image)
    painter.end()
    thumb = clean.scaled(144, 110, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return dict(name=Path(name).name, data=_png(clean), thumb=_png(thumb))


def _read(source, fmt):
    reader = QImageReader(source, fmt)
    reader.setAutoDetectImageFormat(False)
    reader.setAutoTransform(True)
    _size(reader.size())
    if reader.imageCount() > 1:
        raise ValueError("움직이는 이미지 대신 정지 이미지를 선택하세요.")
    return reader.read()


def from_file(path):
    path = Path(path)
    ext = path.suffix.lower()
    if ext not in FORMATS and ext != ".pdf":
        raise ValueError("PNG, JPEG, WebP 또는 한 쪽 PDF를 선택하세요.")
    if path.as_posix().startswith("//") or not path.is_file():
        raise ValueError("로컬 이미지 파일을 선택하세요.")
    if path.stat().st_size > MAX_FILE:
        raise ValueError("파일 한 개의 크기는 24 MiB 이하여야 합니다.")
    if ext == ".pdf":
        pdf = QPdfDocument(None)
        try:
            pdf.load(str(path))
            if pdf.pageCount() != 1:
                raise ValueError("한 쪽짜리 PDF만 첨부할 수 있습니다. 필요한 부분을 캡처해 붙여넣으세요.")
            size = pdf.pagePointSize(0).scaled(EDGE, EDGE, Qt.KeepAspectRatio).toSize()
            _size(size)
            raster = pdf.render(0, size)
        finally:
            pdf.close()
    else:
        raster = _read(str(path), FORMATS[ext])
    return normalize(raster, path.name)


def _stored(image):
    buf = QBuffer()
    data = image["data"]
    if len(data) > MAX_FILE:
        raise ValueError("저장된 이미지가 너무 큽니다.")
    buf.setData(data)
    buf.open(QIODevice.ReadOnly)
    return _read(buf, b"png")


def view_image(parent, image, reattach=None):
    try:
        pix = QPixmap.fromImage(_stored(image))
        _size(pix.size())
    except ValueError as exc:
        QMessageBox.warning(parent, "이미지 열기", str(exc))
        return
    dlg = QDialog(parent)
    dlg.setWindowTitle(image["name"])
    available = dlg.screen().availableGeometry()
    dlg.resize(min(940, int(available.width() * .90)), min(740, int(available.height() * .84)))
    box = QVBoxLayout(dlg)
    area = QScrollArea()
    area.setAlignment(Qt.AlignCenter)
    pic = QLabel()
    area.setWidget(pic)
    box.addWidget(area, 1)
    row = QHBoxLayout()
    box.addLayout(row)
    row.addWidget(QLabel(f"{pix.width()} × {pix.height()}"))
    zoom = QPushButton("실제 크기")
    zoom.setCheckable(True)
    row.addWidget(zoom)
    def resize(actual):
        size = area.maximumViewportSize()
        shown = pix if actual else pix.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        pic.setPixmap(shown)
        pic.resize(shown.size())
        zoom.setText("화면에 맞추기" if actual else "실제 크기")
    zoom.toggled.connect(resize)
    row.addStretch()
    if reattach is not None:
        reuse = QPushButton("다시 첨부")
        reuse.clicked.connect(dlg.accept)
        reuse.setObjectName("primary")
        row.addWidget(reuse)
    close = QPushButton("닫기")
    close.clicked.connect(dlg.reject)
    row.addWidget(close)
    dlg.show()
    resize(False)
    if dlg.exec() and reattach is not None:
        reattach(image)
    dlg.deleteLater()


class ImageTray(QWidget):
    changed = Signal()

    def __init__(self, compose):
        super().__init__(compose.parentWidget())
        self.compose = compose
        self.root = None
        self.images = []
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(6)
        self.row.setAlignment(Qt.AlignLeft)
        self.attach_button = QPushButton("＋ 첨부")
        self.attach_button.setObjectName("flat")
        self.attach_button.setToolTip("이미지 또는 한 쪽 PDF 첨부 · 붙여넣기와 끌어놓기 가능")
        self.attach_button.clicked.connect(self.choose)
        compose.installEventFilter(self)
        compose.viewport().installEventFilter(self)
        self.hide()

    def _insert(self, load):
        try:
            if len(self.images) >= MAX_FILES:
                raise ValueError("한 번에 최대 4장까지 첨부할 수 있습니다.")
            image = load()
            if sum(len(i["data"]) for i in self.images) + len(image["data"]) > MAX_TOTAL:
                raise ValueError("변환한 이미지의 합계가 32 MiB를 넘습니다. 나누어 보내세요.")
            self.images.append(image)
            self._draw()
            return True
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.compose, "이미지 첨부", str(exc))
            return False

    def add(self, image):
        def load():
            copy = normalize(_stored(image), image["name"])
            name = Path(image["name"])
            if not name.anchor and ".." not in name.parts:
                copy["name"] = name.as_posix()
            if "id" in image:
                copy["id"] = image["id"]
            return copy
        return self._insert(load)

    def add_file(self, path):
        def load():
            image = from_file(path)
            resolved = Path(path).resolve()
            if self.root and resolved.is_relative_to(self.root):
                image["name"] = resolved.relative_to(self.root).as_posix()
            return image
        return self._insert(load)

    def clear(self):
        self.images = []
        self._draw()

    def _remove(self, index):
        self.images.pop(index)
        self._draw()

    def _draw(self):
        while self.row.count():
            tile = self.row.takeAt(0).widget()
            tile.hide()
            tile.deleteLater()
        for index, image in enumerate(self.images):
            tile = QPushButton()
            tile.setFixedSize(68, 60)
            tile.setStyleSheet("border:1px solid #d8dfde; border-radius:8px; background:white")
            icon = QPixmap()
            icon.loadFromData(image["thumb"], "PNG")
            tile.setIcon(QIcon(icon))
            tile.setIconSize(QSize(62, 54))
            tile.setToolTip(image["name"] + " · 크게 보기")
            tile.clicked.connect(lambda _, item=image: view_image(self, item))
            remove = QPushButton("×", tile)
            remove.setGeometry(46, 0, 22, 22)
            remove.setStyleSheet("background:#273933;color:white;border:none;border-radius:10px")
            remove.setToolTip("첨부 취소")
            remove.clicked.connect(lambda _, i=index: self._remove(i))
            self.row.addWidget(tile)
        self.setVisible(bool(self.images))
        self.changed.emit()

    def choose(self):
        paths, _ = QFileDialog.getOpenFileNames(self.compose, "이미지 첨부", str(self.root or ""),
                                                "이미지 (*.png *.jpeg *.jpg *.webp *.pdf)")
        self._files(paths)

    def _files(self, paths):
        for path in paths:
            if not self.add_file(path):
                break

    @staticmethod
    def _has_image(mime):
        return mime and (mime.hasImage() or (mime.hasUrls() and any(u.isLocalFile() for u in mime.urls())))

    def _paste(self, mime):
        paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
        if paths:
            self._files(paths)
        else:
            data = mime.imageData()
            if isinstance(data, QPixmap):
                data = data.toImage()
            self._insert(lambda: normalize(data if isinstance(data, QImage) else QImage(), "캡처.png"))

    def eventFilter(self, watched, event):
        if event.type() == QEvent.KeyPress and event.matches(QKeySequence.Paste):
            mime = QApplication.clipboard().mimeData()
            if self._has_image(mime):
                self._paste(mime)
                return True
        if event.type() in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop):
            if self._has_image(event.mimeData()):
                if event.type() == QEvent.Drop:
                    self._paste(event.mimeData())
                event.setDropAction(Qt.CopyAction)
                event.accept()
                return True
        return False
