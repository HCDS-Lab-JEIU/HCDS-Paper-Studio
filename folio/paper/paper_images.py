"""One read-only visual input per manuscript figure."""
import re
import stat
from pathlib import Path, PureWindowsPath

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter

from folio.assistant.chat_images import EDGE, from_file, normalize


def _asset(root, name):
    relative = PureWindowsPath(name)
    if (relative.anchor or not relative.parts or
            any(p.startswith(".") or ":" in p or p.endswith((" ", ".")) for p in relative.parts)):
        raise ValueError("논문 폴더 안의 그림만 참조할 수 있습니다.")
    path = root
    for part in relative.parts:
        path /= part
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("외부로 연결된 그림은 자동으로 참조하지 않습니다.")
    if not stat.S_ISREG(info.st_mode) or not path.resolve().is_relative_to(root):
        raise ValueError("논문 폴더 안의 그림 파일이 아닙니다.")
    return from_file(path)


def _panels(parts):
    """Arrange row-major in source order. Do not invent subfigure letters."""
    gap = 16
    def layout(cols):
        rows = (len(parts) + cols - 1) // cols
        w = (EDGE - gap * (cols - 1)) // cols
        h = (EDGE - gap * (rows - 1)) // rows
        sizes = [im.size().scaled(w, h, Qt.KeepAspectRatio) for im in parts]
        return sum(s.width() * s.height() for s in sizes), cols, rows, sizes

    _, cols, rows, sizes = max(layout(c) for c in range(1, len(parts)+1))
    w, h = max(s.width() for s in sizes), max(s.height() for s in sizes)
    canvas = QImage(w * cols + gap * (cols-1), h * rows + gap * (rows-1), QImage.Format_RGB32)
    canvas.fill(Qt.white)
    painter = QPainter(canvas)
    try:
        for i, (im, size) in enumerate(zip(parts, sizes)):
            x = (i % cols) * (w+gap) + (w-size.width())//2
            y = (i // cols) * (h+gap) + (h-size.height())//2
            painter.drawImage(x, y, im.scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
    finally:
        painter.end()
    return canvas


def _page(figure, doc):
    """Never guess a page from a float's location in the .tex source."""
    number = figure["number"]
    page = str(figure.get("page", ""))
    if not figure.get("verified") or not page or doc is None:
        raise ValueError(f"Figure {number}의 PDF 페이지를 확인할 수 없습니다. 컴파일 후 다시 시도하세요.")
    index = doc.pageIndexForLabel(page)
    if index < 0 and page.isdecimal():
        index = int(page) - 1
    if not 0 <= index < doc.pageCount():
        raise ValueError(f"Figure {number}에 해당하는 PDF 페이지가 없습니다.")

    # A page number by itself is not sufficient: page labels can start over.
    # Require a caption prefix (not merely a reference in running text).
    prefix = rf"(?:figure|fig\.?|그림)\s*{re.escape(str(number))}(?!\w|\.\d)"
    text = doc.getAllText(index).text()
    if not re.search(r"(?im)^\s*(?:\d+[ \t]+)?" + prefix + r"\s*[.:：](?!\d)", text):
        raise ValueError(f"PDF {page}쪽에서 Figure {number}의 캡션을 확인할 수 없습니다.")
    size = doc.pagePointSize(index).scaled(EDGE, EDGE, Qt.KeepAspectRatio).toSize()
    image = normalize(doc.render(index, size), f"Figure {number} · PDF page {page}")
    image["kind"] = "page"
    return image


def render(root, figure, doc=None):
    """Use source pixels when present, or the caption-bearing compiled page.

    A page may include surrounding text and other figures. Its name and kind
    distinguish it from a standalone image in both the UI and model input.
    """
    names = figure.get("images", ())
    if not names or figure.get("needs_page") or len(names) > 8:
        return _page(figure, doc)
    title = f"Figure {figure['number']}"
    if not figure.get("verified"):
        title += " (source estimate)"
    try:
        root = Path(root).resolve()
        if len(names) == 1:
            image = _asset(root, names[0])
            image.update(name=f"{title} · {image['name']}", kind="asset")
            return image
        parts = [QImage.fromData(_asset(root, name)["data"], "PNG") for name in names]
    except OSError as error:
        raise ValueError(f"{title}의 그림 파일을 읽을 수 없습니다.") from error
    image = normalize(_panels(parts), f"{title} · panels in source order")
    image["kind"] = "panels"
    return image
