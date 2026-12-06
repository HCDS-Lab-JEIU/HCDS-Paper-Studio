"""Local, bounded image attachments for the chat composer."""
from pathlib import Path
from html.parser import HTMLParser
import re
from PySide6.QtCore import QUrl, QTimer
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import QPlainTextEdit

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QSize, Qt, Signal
from PySide6.QtGui import QColorSpace, QIcon, QImage, QImageReader, QKeySequence, QPainter, QPixmap
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)
from folio.editor.design import icon


MAX_FILES = 4
MAX_FILE = 24 * 1024**2
MAX_TOTAL = 32 * 1024**2
MAX_PIXELS = 32_000_000
EDGE = 2048
FORMATS = {".png": b"png", ".jpg": b"jpeg", ".jpeg": b"jpeg", ".webp": b"webp"}


class ImageSource(HTMLParser):
    src = None
    has_text = False

    def handle_data(self, data):
        if data.strip():
            self.has_text = True

    def handle_starttag(self, tag, attrs):
        if tag == "img" and not self.src:
            self.src = dict(attrs).get("src")


def web_image(mime):
    source = ImageSource()
    if mime.hasHtml():
        try:
            source.feed(mime.html())
        except (AssertionError, ValueError):
            return None
        if source.has_text and not mime.hasUrls():
            return None
    urls = mime.urls()
    if source.src:
        urls.insert(0, QUrl(source.src))
    for url in urls:
        if url.scheme() != "https" or not url.host():
            continue
        github = url.host() == "github.com"
        if (source.src or Path(url.path()).suffix.lower() in FORMATS
                or github and url.path().startswith("/user-attachments/assets/")):
            if github and re.match(r"^/[^/]+/[^/]+/blob/", url.path()):
                url = QUrl(url.toString(QUrl.FullyEncoded).replace("/blob/", "/raw/", 1))
            return url


def encoded_image(data, name):
    if len(data) > MAX_FILE:
        raise ValueError("24 MB 이하의 이미지를 선택하세요.")
    buffer = QBuffer()
    buffer.setData(data)
    buffer.open(QIODevice.ReadOnly)
    fmt = bytes(QImageReader.imageFormat(buffer))
    if fmt not in FORMATS.values():
        raise ValueError("PNG, JPEG 또는 WebP 이미지를 복사해 붙여넣으세요.")
    return normalize(_read(buffer, fmt), name)


class ChatEditor(QPlainTextEdit):
    def canInsertFromMimeData(self, mime):
        return ImageTray._has_image(mime) or super().canInsertFromMimeData(mime)

    def insertFromMimeData(self, mime):
        if self.tray._has_image(mime):
            self.tray._paste(mime)
        else:
            super().insertFromMimeData(mime)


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
        compose.tray = self
        self.network = QNetworkAccessManager(self)
        self.pending = set()
        self.root = None
        self.images = []
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(6)
        self.row.setAlignment(Qt.AlignLeft)
        self.attach_button = QPushButton(icon("paperclip", "#475569"), "첨부")
        self.attach_button.setObjectName("flat")
        self.attach_button.setToolTip("이미지 또는 한 쪽 PDF 첨부 · 붙여넣기와 끌어놓기 가능")
        self.attach_button.clicked.connect(self.choose)
        compose.installEventFilter(self)
        compose.viewport().installEventFilter(self)
        self.hide()

    def _insert(self, load):
        try:
            if len(self.images) + len(self.pending) >= MAX_FILES:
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
        for reply in list(self.pending):
            self.pending.remove(reply)
            reply.abort()
        self.attach_button.setText("첨부")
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
            tile.setStyleSheet(
                "QPushButton{border:1px solid #cbd5e1;border-radius:6px;padding:0;background:white}"
                "QPushButton:hover,QPushButton:focus{border-color:#2563eb}"
            )
            thumb = QPixmap()
            thumb.loadFromData(image["thumb"], "PNG")
            tile.setIcon(QIcon(thumb))
            tile.setIconSize(QSize(62, 54))
            tile.setAccessibleName(image["name"] + " 크게 보기")
            tile.setToolTip(image["name"] + " · 크게 보기")
            tile.clicked.connect(lambda _, item=image: view_image(self, item))
            remove = QPushButton(icon("close", "#ffffff"), "", tile)
            remove.setGeometry(46, 0, 22, 22)
            remove.setStyleSheet(
                "QPushButton{background:#334155;border:1px solid white;border-radius:11px;padding:0}"
                "QPushButton:hover,QPushButton:focus{background:#b42338}"
            )
            remove.setAccessibleName(image["name"] + " 첨부 취소")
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
        return bool(mime and (mime.hasImage() or any(u.isLocalFile() for u in mime.urls())
                    or any(mime.hasFormat(f) for f in ("image/png", "image/jpeg", "image/webp", "PNG"))
                    or web_image(mime)))

    def _paste(self, mime):
        paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
        if paths:
            self._files(paths)
            return
        if mime.hasImage():
            data = mime.imageData()
            if isinstance(data, QPixmap):
                data = data.toImage()
            if isinstance(data, QImage) and not data.isNull():
                self._insert(lambda: normalize(data, "캡처.png"))
                return
        for fmt in ("image/png", "image/jpeg", "image/webp", "PNG"):
            if mime.hasFormat(fmt):
                self._insert(lambda: encoded_image(mime.data(fmt), "캡처.png"))
                return
        url = web_image(mime)
        if url:
            self._download(url)

    def _download(self, url):
        if len(self.pending) + len(self.images) >= MAX_FILES:
            QMessageBox.information(self.compose, "첨부", "이미지는 최대 4장까지 첨부할 수 있습니다.")
            return
        reply = self.network.get(QNetworkRequest(url))
        self.pending.add(reply)
        self.attach_button.setText("불러오는 중…")
        timer = QTimer(reply)
        timer.setSingleShot(True)
        timer.timeout.connect(reply.abort)
        timer.start(20000)
        reply.readyRead.connect(lambda: reply.abort() if reply.bytesAvailable() > MAX_FILE else None)

        def finish():
            timer.stop()
            reply.deleteLater()
            if reply not in self.pending:
                return
            self.pending.remove(reply)
            if not self.pending:
                self.attach_button.setText("첨부")
            if reply.error() != QNetworkReply.NoError:
                QMessageBox.information(self.compose, "첨부", "이미지를 불러오지 못했습니다. 브라우저에서 이미지 복사를 사용하세요.")
                return
            self._insert(lambda: encoded_image(reply.readAll(), url.fileName() or "웹 이미지"))

        reply.finished.connect(finish)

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
