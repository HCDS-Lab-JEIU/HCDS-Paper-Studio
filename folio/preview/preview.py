"""Live PDF compilation and a navigable tree of literal LaTeX file references."""
from __future__ import annotations

import os
import hashlib
from folio.preview import syncmap
from functools import partial
from folio import ROOT, FROZEN
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time

from folio.preview.safe_aux import eligible
from folio.paper.figures import FigureCache
from folio.paper.references import ReferenceCache
from folio.editor.design import icon

from PySide6.QtCore import (
    QBuffer, QIODevice, QMargins, QSaveFile, QStandardPaths, Qt, QTimer, Signal, Slot,
)
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QGraphicsScene, QGraphicsView, QHBoxLayout,
    QLabel, QMessageBox, QStackedWidget, QToolButton, QVBoxLayout, QWidget, QMenu, QProgressDialog,
)


def tectonic_path():
    if FROZEN:
        exe = ROOT / "tools" / "tectonic.exe"
        if not exe.is_file():
            raise RuntimeError("포함된 LaTeX 엔진을 찾지 못했습니다. 배포 ZIP 전체를 다시 풀어주세요.")
        return str(exe)
    found = shutil.which("tectonic")
    if found:
        return str(Path(found).resolve())
    saved = (ROOT / "tools.txt")
    if saved.exists():
        paths = saved.read_text(encoding="utf-8-sig").splitlines()
        if paths and Path(paths[0]).is_file():
            return paths[0]
    raise RuntimeError("Tectonic을 찾지 못했습니다. tectonic 실행 파일을 PATH에 추가해 주세요.")


def _stamp(s):
    return s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _tree(root, cancel, skip=None):
    """Collect entries via scandir so Windows can reuse directory metadata."""
    entries = {Path("."): None}
    pending = [Path(".")]
    while pending:
        folder = pending.pop()
        with os.scandir(root / folder) as children:
            for item in children:
                if cancel.is_set():
                    raise InterruptedError
                rel = folder / item.name
                if skip and (item.name.startswith(".") or root / rel == skip
                             or item.name in ("node_modules", "__pycache__")
                             or item.name.lower().endswith((".aux", ".log", ".synctex.gz", ".toc", ".fls", ".fdb_latexmk"))):
                    continue
                info = item.stat(follow_symlinks=False)
                # Name-surrogate reparse points include junctions and links.
                # Ordinary cloud-synced files can also have a reparse tag.
                if item.is_symlink() or getattr(info, "st_reparse_tag", 0) & 0x20000000:
                    if skip:
                        continue
                    raise OSError("임시 폴더에서 링크가 발견되었습니다.")
                if item.is_dir(follow_symlinks=False):
                    entries[rel] = None
                    pending.append(rel)
                elif item.is_file(follow_symlinks=False):
                    entries[rel] = _stamp(info)
    return entries


def _snapshot(root, dest, overlays, cancel, cache=None, figures=None, relative=None):
    """Mirror project inputs. Only disposable preview workspaces use the cache."""
    inputs = _tree(root, cancel, skip=dest.parent)
    for path, content in overlays.items():
        rel = path.resolve().relative_to(root)
        inputs[rel] = content
        for parent in rel.parents:
            inputs.setdefault(parent, None)
    count = figures.prepare(root, inputs, relative, cancel) if figures and relative else 0

    # Rebuild after deletions or unexpected entries so stale inputs cannot
    # shadow lookups. Check the actual private tree, including partial copies.
    previous = _tree(dest, cancel) if cache and dest.is_dir() else {}
    if cache and (previous.keys() != cache.keys() or not previous.keys() <= inputs.keys()
                  or any((v is None) != (inputs[k] is None) for k, v in previous.items())):
        if dest.exists():
            shutil.rmtree(dest)
        cache.clear()
        previous.clear()
    for rel, value in inputs.items():
        if value is None and rel not in previous:
            (dest / rel).mkdir(parents=True, exist_ok=True)
            if cache is not None:
                cache[rel] = None
    for rel, value in inputs.items():
        if cancel.is_set():
            raise InterruptedError
        if value is None:
            continue
        target = dest / rel
        if cache is not None:
            # DirEntry.stat on Windows does not return the file ID. Include
            # it to catch atomic saves that preserve size and timestamps.
            key = value if isinstance(value, (bytes, str)) else (value, (root / rel).stat().st_ino)
            if cache.get(rel) == (key, previous.get(rel)):
                continue
        if isinstance(value, str):
            target.write_text(value, encoding="utf-8", newline="")
        elif isinstance(value, bytes):
            target.write_bytes(value)
        else:
            shutil.copyfile(root / rel, target)
        if cache is not None:
            cache[rel] = key, _stamp(target.stat())
    return count


class Workspace:
    """Single-worker preview cache. Inputs are copies, never links to the project."""
    def __init__(self):
        self.temp = None
        self.root = None
        self.cache = {}
        self.figures = FigureCache()
        self.references = ReferenceCache()
        self.optimized = False
        self.aux = None
        self.labels = {}

    def close(self):
        if self.temp:
            self.temp.cleanup()
        self.temp = self.root = None
        self.cache.clear()
        self.figures.clear()
        self.references = ReferenceCache()
        self.optimized = False
        self.aux = None
        self.labels = {}

    def snapshot(self, root, overlays, cancel, relative=None):
        if self.root != root:
            self.close()
            self.temp = tempfile.TemporaryDirectory(prefix="folio-preview-")
            self.root = root
        src = Path(self.temp.name).resolve() / "src"
        try:
            self.optimized = bool(_snapshot(root, src, overlays, cancel, self.cache, self.figures, relative))
        except InterruptedError:
            raise
        except Exception:
            # A failed write may have left a partial file.
            self.close()
            raise
        return src

    def compile(self, root, main, overlays, cancel):
        self.labels = {}
        return _compile(root, main, overlays, cancel, self)

    def render(self, src, relative, exe, cancel):
        labels = {}
        render = partial(_render, labels=labels)
        result = self.references.render(src, relative, exe, cancel, render)
        if result is not None:
            self.labels = labels
            self.aux = None
            self.optimized = True
            return result
        tex = src / relative
        # Reuse only plain structural data from the last successful run of
        # this main file. Changing the preamble or other inputs starts cold.
        preamble, begin, _ = tex.read_bytes().partition(b"\\begin{document}")
        context = (relative, preamble, {k: v for k, v in self.cache.items() if k != relative})
        seed = self.aux[1] if self.aux and self.aux[0] == context else None
        aux_path = tex.with_suffix(".aux")
        keep = bool(begin) and not aux_path.exists() and self._can_seed(context)
        if seed and keep:
            aux_path.write_bytes(seed)
            try:
                result = render(exe, tex, cancel, keep=True)
            except RuntimeError:
                if cancel.is_set():
                    raise
                self.aux = None
                result = None
            finally:
                aux_path.unlink(missing_ok=True)
        else:
            result = None
        if result is None:
            self.aux = None
            result = render(exe, tex, cancel, keep=keep)
        data, output, aux = result
        self.aux = (context, aux) if aux and eligible(aux) else None
        self.labels = labels
        return data, output

    @staticmethod
    def _can_seed(context):
        _, preamble, dependencies = context
        return (not any(path.suffix.lower() in {".bib", ".bbl"} for path in dependencies)
                and b"biblatex" not in preamble)


def compile_pdf(root: Path, main: Path, overlays: dict[Path, str]) -> bytes:
    """Compile a fresh snapshot. Never write build products in the manuscript."""
    return _compile(root, main, overlays, threading.Event())[0]


def _compile(root, main, overlays, cancel, workspace=None, *, labels=None):
    root = root.resolve()
    relative = main.resolve().relative_to(root)
    exe = tectonic_path()
    if workspace is not None:
        src = workspace.snapshot(root, overlays, cancel, relative)
        return syncmap.attach(workspace.render(src, relative, exe, cancel),src,relative,workspace.figures.originals)
    with tempfile.TemporaryDirectory(prefix="folio-source-") as folder:
        src = Path(folder).resolve() / "src"
        _snapshot(root, src, overlays, cancel)
        return syncmap.attach(_render(exe, src / relative, cancel, labels=labels)[:2],src,relative,{})


_LABEL = re.compile(r"(?m)^\\newlabel\{([^{}\r\n]{1,512})\}\{\{([A-Za-z0-9.()-]{1,48})\}"
                    r"\{([A-Za-z0-9.()-]{1,48})\}")


def compiled_labels(files):
    """Read literal number and page fields only. Never evaluate aux TeX."""
    result = {}
    duplicates = set()
    for path, data in files.items():
        if path.suffix != ".aux":
            continue
        for key, number, page in _LABEL.findall(data.decode("utf-8", errors="replace")):
            if key in result:
                duplicates.add(key)
            result[key] = number, page
    for key in duplicates:
        del result[key]
    return result


def _render(exe, tex, cancel, keep=False, collect=None, *, labels=None):
    # The output directory is always empty, including on a retry.
    with tempfile.TemporaryDirectory(prefix="folio-") as folder:
        base = Path(folder).resolve()
        out = base / "out"
        out.mkdir()
        if collect is not None or labels is not None:
            for d, _, _ in os.walk(tex.parent):
                (out / Path(d).relative_to(tex.parent)).mkdir(exist_ok=True)
        if cancel.is_set():
            raise InterruptedError
        if not tex.is_file():
            raise RuntimeError("메인 .tex 파일을 확인해 주세요.")
        options = ["--keep-intermediates"] if keep or labels is not None else []
        with (base / "output.log").open("w+b") as log:
            with subprocess.Popen(
                [exe, "--untrusted", "--synctex", *options, "--color", "never", "--outdir", str(out), "--", tex.name],
                cwd=tex.parent, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ) as proc:
                deadline = time.monotonic() + 300
                while True:
                    if cancel.is_set() or time.monotonic() > deadline:
                        proc.kill()
                        raise TimeoutError("컴파일이 중단되었습니다. 패키지 다운로드 연결을 확인하고 다시 시도해 주세요.")
                    try:
                        proc.wait(timeout=0.05)
                        break
                    except subprocess.TimeoutExpired:
                        pass
            log.seek(0)
            output = log.read().decode("utf-8", errors="replace")
        pdf = out / tex.with_suffix(".pdf").name
        if proc.returncode or not pdf.exists() or re.search(r"^error:", output, re.M):
            raise RuntimeError(output[-16000:] or "PDF가 생성되지 않았습니다.")
        data = syncmap.Document(pdf.read_bytes())
        sync = pdf.with_suffix(".synctex.gz")
        if sync.is_file():
            data.sync = sync.read_bytes()
        if not data.startswith(b"%PDF"):
            raise RuntimeError("생성된 PDF를 읽을 수 없습니다.")
        if collect is not None or labels is not None:
            suffixes = {".aux",".out",".bbl",".toc",".lof",".lot"} if collect is not None else {".aux"}
            files = [p for p in out.rglob("*") if p.is_file() and p.suffix in suffixes]
            produced = {}
            if sum(p.stat().st_size for p in files) <= 8 * 1024**2:
                produced = {p.relative_to(out): p.read_bytes() for p in files}
            if collect is not None:
                collect.update(produced)
            if labels is not None:
                # BibTeX may reject a speculative render and retry. Replace
                # labels with this render's own outputs, never merge them.
                labels.clear()
                labels.update(compiled_labels(produced))
        aux_path = out / tex.with_suffix(".aux").name
        aux = aux_path.read_bytes() if keep and aux_path.is_file() and aux_path.stat().st_size < 65536 else None
        return data, output[-16000:], aux


_EXTENSIONS = {
    "input": (".tex",), "include": (".tex",), "subfile": (".tex",),
    "includegraphics": (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg"),
    "bibliography": (".bib",), "addbibresource": (".bib",),
    "usepackage": (".sty",), "documentclass": (".cls",), "bibliographystyle": (".bst",),
}
_REF = re.compile(r"\\(" + "|".join(_EXTENSIONS) + r")\*?\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}")


def _literal_path(name):
    return name and not re.search(r'[\\#*:?<>"|\x00-\x1f]|^/', name)


def dependencies(root, main, overlays):
    """Flatten a static dependency tree. Repeated references stop at the link."""
    root, main = root.resolve(), main.resolve()
    rows, seen, graphic_dirs = [], set(), []

    def visit(file, parent, command, depth):
        if not file.is_relative_to(root) or len(rows) >= 300:
            return
        index = len(rows)
        exists = file in overlays or file.is_file()
        rows.append((file, parent, command, depth, exists, file in seen))
        if (not exists or file in seen or depth >= 24
                or file.suffix.lower() not in (".tex", ".cls", ".sty")):
            return
        seen.add(file)
        try:
            source = overlays[file] if file in overlays else file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        source = re.sub(r"(?<!\\)%[^\n]*", "", source)
        for paths in re.findall(r"\\graphicspath\s*\{((?:\s*\{[^{}]*\}\s*)+)\}", source):
            graphic_dirs.extend(main.parent / name for name in re.findall(r"\{([^{}]*)\}", paths)
                                if _literal_path(name))
        for cmd, value in _REF.findall(source):
            entries = value.split(",") if cmd in ("bibliography", "usepackage") else [value]
            for name in entries:
                name = name.strip().strip('"')
                if not _literal_path(name):
                    continue
                dirs = [main.parent, file.parent, root]
                if cmd == "includegraphics":
                    dirs += graphic_dirs
                suffixes = ("",) if Path(name).suffix else (*_EXTENSIONS[cmd], "")
                options = []
                for d in dict.fromkeys(dirs):
                    for suffix in suffixes:
                        path = Path(os.path.normpath(d / (name + suffix)))
                        if not path.is_relative_to(root) or path.is_reserved():
                            continue
                        try:
                            if path.resolve() == path:
                                options.append(path)
                        except (OSError, RuntimeError, ValueError):
                            continue
                target = next((p for p in options if p in overlays or p.is_file()), None)
                if target is None and options and cmd not in ("usepackage", "documentclass", "bibliographystyle"):
                    target = options[0]
                if target:
                    visit(target, index, cmd, depth + 1)
                if len(rows) >= 300:
                    return

    visit(main, -1, "", 0)
    return rows


class Graph(QGraphicsView):
    openFile = Signal(object)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setFrameShape(QFrame.NoFrame)
        self.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        grid = QPixmap(16, 16)
        grid.fill(QColor("#f5f8fc"))
        painter = QPainter(grid)
        painter.setPen(QColor("#cbd5e1"))
        painter.drawPoint(8, 8)
        painter.end()
        self.setBackgroundBrush(QBrush(grid))
        self.icons = {
            key: icon(key, color).pixmap(44, 44)
            for key, color in (("graph", "#ffffff"), ("code", "#2563eb"),
                               ("image", "#7c3aed"), ("file", "#475569"))
        }

    def populate(self, root, rows):
        scene = self.scene()
        scene.clear()
        for i, (file, parent, cmd, depth, exists, repeated) in enumerate(rows):
            x, y = depth * 30, i * 72
            if i:
                edge = QPainterPath()
                edge.moveTo(x - 15, parent * 72 + 58)
                edge.lineTo(x - 15, y + 23)
                edge.quadTo(x - 15, y + 29, x - 9, y + 29)
                edge.lineTo(x, y + 29)
                scene.addPath(edge, QPen(QColor("#93add6"), 1.5)).setZValue(-1)
            shape = QPainterPath()
            shape.addRoundedRect(x, y, 250, 58, 6, 6)
            border = "#cbd5e1" if exists else "#f1a4ae"
            card = scene.addPath(shape, QPen(QColor(border if i else "#1d4ed8")),
                                 QColor("#ffffff" if i else "#2563eb"))
            name = file.relative_to(root.resolve()).as_posix()
            card.setToolTip(name)
            subtitle = ("\\" + cmd if i else "메인 문서")
            if not exists:
                subtitle += "  ·  파일 없음"
            elif repeated:
                subtitle += "  ·  다시 참조"
            if exists and file.suffix.lower() in (".tex", ".bib", ".cls", ".sty", ".bst"):
                card.setData(0, str(file))
                card.setCursor(Qt.PointingHandCursor)
            kind = "image" if cmd == "includegraphics" else "code" if file.suffix.lower() == ".tex" else "file"
            glyph = scene.addPixmap(self.icons[kind if i else "graph"])
            glyph.setParentItem(card)
            glyph.setTransformationMode(Qt.SmoothTransformation)
            glyph.setScale(22 / glyph.boundingRect().width())
            glyph.setPos(x + 13, y + 18)
            for label, top, size, color in [
                (name, 8, 14, "#1e293b" if i else "#ffffff"),
                (subtitle, 30, 12, "#ffffff" if not i else "#64748b" if exists else "#b42338"),
            ]:
                font = QFont("Segoe UI")
                font.setPixelSize(size)
                font.setWeight(QFont.DemiBold if top == 8 else QFont.Normal)
                title = scene.addSimpleText(QFontMetrics(font).elidedText(label, Qt.ElideMiddle, 190), font)
                title.setParentItem(card)
                title.setPos(x + 46, y + top)
                title.setBrush(QColor(color))
        scene.setSceneRect(scene.itemsBoundingRect().adjusted(-20, -24, 20, 24))

    def mousePressEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if item and event.button() == Qt.LeftButton:
            path = (item.parentItem() or item).data(0)
            if path:
                self.openFile.emit(Path(path))
                return
        super().mousePressEvent(event)


class Preview(QWidget):
    jump = Signal(str, str)
    syncJump = Signal(object, str, str)
    EDIT_DELAY = 180
    MAX_WAIT = 1.0
    openFile = Signal(object)
    labelsChanged = Signal()
    _result = Signal(int, object, str, object)

    def __init__(self):
        super().__init__()
        self._source = self._worker = None
        self._workspace = Workspace()
        self._version = 0
        self._cancel = threading.Event()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._start)
        self._result.connect(self._complete)
        self.stack = QStackedWidget()
        self.doc = QPdfDocument(self)
        self.buffer = QBuffer(self)
        from folio.preview.reading import ReadingView
        self.view = ReadingView(self)
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setDocumentMargins(QMargins(22, 22, 22, 22))
        self.view.setPageSpacing(15)
        self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.view.setDocument(self.doc)
        self.view.setToolTip("클릭 · 단어 강조 / 드래그 · 범위 강조 / 더블클릭 · 원문 이동 / Esc · 해제")
        palette = self.view.palette()
        for role in (QPalette.Dark, QPalette.Mid, QPalette.Window):
            palette.setColor(role, QColor("#e7ecf3"))
        palette.setColor(QPalette.Base, QColor("white"))
        self.view.setPalette(palette)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setTextFormat(Qt.PlainText)
        self.empty.setStyleSheet("color:#475569; background:#f5f8fc; padding:24px")
        self.graph = Graph()
        self.graph.openFile.connect(self.openFile)
        for widget in (self.empty, self.view, self.graph):
            self.stack.addWidget(widget)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.stack, 1)
        footer = QFrame()
        footer.setObjectName("previewFooter")
        footer.setStyleSheet("QFrame#previewFooter{background:#f8fafc;border-top:1px solid #dce3ee}")
        bar = QHBoxLayout(footer)
        bar.setContentsMargins(6, 3, 6, 3)
        bar.setSpacing(2)
        layout.addWidget(footer)

        def button(label, hint, action, glyph=None):
            b = QToolButton()
            b.setText(label)
            if glyph:
                b.setIcon(icon(glyph, "#475569"))
                b.setAccessibleName(hint)
            b.setToolTip(hint)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(action)
            b.setStyleSheet(self._button_style("#334155"))
            bar.addWidget(b)
            return b

        self.main_selector = QToolButton()
        self.main_selector.setCursor(Qt.PointingHandCursor)
        self.main_selector.setStyleSheet(self._button_style("#475569"))
        self.main_selector.setIcon(icon("file", "#2563eb"))
        self.main_selector.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        layout.insertWidget(0, self.main_selector)
        self.status = button("", "컴파일 로그 열기", self._show_log)
        button("", "다시 컴파일", self.refresh, "refresh")
        self.fast = True
        self.quality = button("빠른 보기 ∨", "미리보기 컴파일 방식", self._quality_menu)
        bar.addStretch()
        self.minus = button("", "축소", lambda: self._zoom(1/1.2), "minus")
        self.fit = button("너비 맞춤", "페이지 너비에 맞추기", lambda: self._zoom(0))
        self.plus = button("", "확대", lambda: self._zoom(1.2), "plus")
        self._mode = "pdf"
        self.reset()

    @staticmethod
    def _button_style(color):
        return ("QToolButton{border:1px solid transparent;border-radius:5px;font-size:12px;"
                "padding:3px 4px;background:transparent;color:" + color + "}"
                "QToolButton:hover{background:#e2edff}QToolButton:focus{border-color:#2563eb}"
                "QToolButton:disabled{color:#64748b}")

    def jump_failed(self):
        from PySide6.QtWidgets import QToolTip
        from PySide6.QtGui import QCursor
        QToolTip.showText(QCursor.pos(), "원문 위치를 찾지 못했습니다. 주변 본문을 더블클릭하세요.", self.view)


    def _zoom(self, factor):
        if not factor:
            self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
            self.fit.setText("너비 맞춤")
        elif self.doc.pageCount():
            scale = self.view.zoomFactor()
            if self.view.zoomMode() == QPdfView.ZoomMode.FitToWidth:
                width = self.doc.pagePointSize(0).width() * self.view.logicalDpiX() / 72
                scale = (self.view.viewport().width() - 44) / width
            self.view.setZoomMode(QPdfView.ZoomMode.Custom)
            self.view.setZoomFactor(max(.2, min(4., scale * factor)))
            self.fit.setText(f"{self.view.zoomFactor():.0%}")

    def _quality_menu(self):
        menu = QMenu(self)
        fast = menu.addAction("빠른 보기 · 그림과 참고문헌 재사용")
        exact = menu.addAction("원본 보기 · 매번 전체 컴파일")
        for action in (fast, exact):
            action.setCheckable(True)
        (fast if self.fast else exact).setChecked(True)
        choice = menu.exec(self.quality.mapToGlobal(self.quality.rect().topLeft()))
        if choice in (fast, exact) and self.fast != (choice == fast):
            self.fast = choice == fast
            self.quality.setText("빠른 보기 ∨" if self.fast else "원본 보기 ∨")
            self.refresh()
        menu.deleteLater()

    def shutdown(self):
        self.view.invalidate()
        self._version += 1
        self._timer.stop()
        self._cancel.set()
        self._source = None
        self.labels = {}
        if self._worker:
            self._worker.join()
        self._workspace.close()

    def reset(self):
        self.view.invalidate()
        self._version += 1
        self._floor = self._version
        self._fresh = True
        self._pending_since = None
        self._cancel.set()
        self._timer.stop()
        self._source = None
        self._pdf = None
        self.labels = {}
        self._log = ""
        self.doc.close()
        self.buffer.close()
        self.graph.scene().clear()
        self._zoom(0)
        self.empty.setText("메인 LaTeX 문서를 선택해 주세요.")
        self.status.setText("문서 대기")
        self.status.setStyleSheet(self._button_style("#475569"))
        self.main_selector.setText("미리보기 문서 선택 ∨")
        self.main_selector.setEnabled(False)
        self.stack.setCurrentWidget(self.empty)
        self.labelsChanged.emit()

    def _cache_path(self):
        base = QStandardPaths.writableLocation(QStandardPaths.GenericCacheLocation)
        if not base:
            raise OSError("캐시 폴더를 찾을 수 없습니다.")
        key = "\0".join(os.path.normcase(str(p)) for p in self._source[:2])
        return Path(base) / "Folio" / "preview" / (hashlib.sha256(key.encode()).hexdigest() + ".pdf")

    def _remember(self):
        if not self._pdf or self._source[2]:
            return
        try:
            path = self._cache_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            for dest,content in ((path,self._pdf),(path.with_suffix(".sync"),getattr(self._pdf,"sync",b""))):
                out = QSaveFile(str(dest))
                if out.open(QIODevice.WriteOnly) and out.write(content) == len(content):
                    out.commit()
        except OSError:
            pass  # An unavailable cache must not prevent live preview.

    def update_source(self, root, main, overlays):
        if not root or not main:
            self.reset()
            return
        if self._source and self._source[:2] != (root, main):
            self.reset()
        source = (root, main, dict(overlays))
        if self._source == source:
            return
        first = self._source is None
        self._source = source
        self._schedule(0 if first else self.EDIT_DELAY)
        if first:
            name = str(main.relative_to(root))
            label = self.main_selector.fontMetrics().elidedText(name, Qt.ElideMiddle, 190)
            self.main_selector.setText("미리보기 문서 · " + label.replace("&", "&&") + " ∨")
            self.main_selector.setToolTip(name + "\n클릭하여 메인 TeX 파일 변경")
            self.main_selector.setEnabled(True)
            try:
                path = self._cache_path()
                data = syncmap.Document(path.read_bytes())
                try:
                    data.sync = path.with_suffix(".sync").read_bytes()
                except OSError:
                    pass
                if data.startswith(b"%PDF") and self._display(data):
                    self.status.setText("이전 PDF · 갱신 중")
            except OSError:
                pass

    def saved(self, path, text):
        # A successful save has moved identical source from memory to disk.
        # Replace the tuple, leaving any in-flight job's inputs untouched.
        if self._source:
            root, main, overlays = self._source
            if overlays.get(path) == text:
                self._source = (root, main, {p: s for p, s in overlays.items() if p != path})
                self._remember()

    def refresh(self, delay=0):
        # F5 also picks up externally changed assets with preserved timestamps.
        self._fresh = True
        self._floor = self._version + 1
        self._cancel.set()
        self._schedule(delay)

    def _schedule(self, delay):
        if self._source:
            now = time.monotonic()
            if self._pending_since is None:
                self._pending_since = now
                self.status.setStyleSheet(self._button_style("#475569"))
                self.status.setText("업데이트 중…")
                self.empty.setText("PDF를 만드는 중입니다…")
            self._version += 1
            was_current = self._pdf is not None
            self._pdf, self._log = None, ""
            self.labels = {}
            if was_current:
                self.labelsChanged.emit()
            remaining = max(0, int((self.MAX_WAIT - (now - self._pending_since))*1000))
            # Keep only the latest pending edit. Never restart a running TeX
            # pass on each keystroke, or a long paragraph may never render.
            if not self._worker or remaining or self._mode == "graph":
                self._timer.start(min(int(delay), remaining) if not self._worker else int(delay))
            else:
                self._timer.stop()

    def set_mode(self, mode):
        self._mode = mode
        graph = mode == "graph"
        for b in (self.plus, self.minus, self.fit):
            b.setVisible(not graph)
        if graph and self._source:
            rows = dependencies(*self._source)
            self.graph.populate(self._source[0], rows)
            self.stack.setCurrentWidget(self.graph)
        else:
            self.stack.setCurrentWidget(self.view if self.doc.pageCount() else self.empty)

    def _start(self):
        if not self._source:
            return
        if self._mode == "graph":
            self.set_mode(self._mode)
        if self._worker:
            return
        self._pending_since = None
        fresh, self._fresh = self._fresh, False
        fast = self.fast
        self._cancel = threading.Event()
        version, args, cancel = self._version, self._source, self._cancel

        def run():
            labels = {}
            try:
                if fresh:
                    self._workspace.close()
                if fast:
                    data, log = self._workspace.compile(*args, cancel)
                    labels = self._workspace.labels
                else:
                    data, log = _compile(*args, cancel, labels=labels)
            except Exception as exc:
                data, log = None, str(exc)
            self._result.emit(version, data, log, labels)

        self._worker = threading.Thread(target=run, daemon=True)
        self._worker.start()

    @Slot(int, object, str, object)
    def _complete(self, version, data, log, labels=None):
        self._worker = None
        if not self._source:
            return
        if version != self._version:
            # A partial catch-up during continuous typing is display-only.
            # Never show another project's PDF or export a superseded result.
            if not self._timer.isActive() or (self._pending_since is not None and
                    time.monotonic() - self._pending_since >= self.MAX_WAIT):
                self._timer.stop()
                self._start()
            if data and version >= self._floor and self._display(data):
                self.status.setText("갱신 중 · 이전 PDF")
            return
        if data:
            if self._display(data):
                self._pdf = data
                self._remember()
            else:
                log += "\nPDF를 열 수 없습니다."
        self._log = log
        if self._pdf:
            warning = re.search(r"^warning:(?! accessing absolute path .[a-z]:[/\\]windows[/\\]fonts[/\\])|Missing character:", log, re.I | re.M)
            self.status.setStyleSheet(self._button_style("#92400e" if warning else "#1d4ed8"))
            self.status.setText(f"●  {self.doc.pageCount()}쪽" + (" · 경고" if warning else ""))
        else:
            self.status.setStyleSheet(self._button_style("#b42338"))
            self.status.setText("오류 · 이전 PDF" if self.doc.pageCount() else "오류 보기")
            self.empty.setText("PDF를 만들지 못했습니다.\n하단에서 오류를 확인해 주세요.")
        if self._mode == "pdf":
            self.set_mode("pdf")
        self.labels = labels if self._pdf and labels else {}
        self.labelsChanged.emit()

    def _display(self, data):
        if self.doc.pageCount() and self.buffer.data()==data:
            self.view.set_sync(data)
            return True
        self.view.invalidate()
        y = self.view.verticalScrollBar().value()
        x = self.view.horizontalScrollBar().value()
        self.doc.close()
        self.buffer.close()
        self.buffer.setData(data)
        self.buffer.open(QIODevice.ReadOnly)
        self.doc.load(self.buffer)
        self.view.set_sync(data)
        if not self.doc.pageCount():
            return False
        if self._mode == "pdf":
            self.stack.setCurrentWidget(self.view)
        self.view.verticalScrollBar().setValue(y)
        self.view.horizontalScrollBar().setValue(x)
        return True

    def _show_log(self):
        if self._log:
            msg = QMessageBox(self)
            msg.setWindowTitle("컴파일 로그")
            msg.setTextFormat(Qt.PlainText)
            summary = next((s for s in self._log.splitlines() if s.startswith("error:")), "")
            msg.setText("컴파일 완료" if self._pdf else (summary or self._log[-300:]))
            msg.setDetailedText(self._log)
            msg.exec()

    def _original(self):
        """Build the export from original inputs without freezing Qt or altering the preview."""
        args = self._source
        cancel = threading.Event()
        result = []
        def build():
            try:
                result.append(_compile(*args, cancel)[0])
            except Exception as e:
                result.append(e)
        dialog = QProgressDialog("원본 그림과 참고문헌으로 PDF를 만들고 있습니다…", "취소", 0, 0, self)
        dialog.setWindowTitle("PDF 내보내기")
        dialog.setWindowModality(Qt.ApplicationModal)
        worker = threading.Thread(target=build, daemon=True)
        poll = QTimer(dialog)
        poll.timeout.connect(lambda: dialog.accept() if not worker.is_alive() else None)
        worker.start()
        poll.start(80)
        accepted = dialog.exec()
        poll.stop()
        cancel.set()
        worker.join()
        dialog.deleteLater()
        if not accepted or not result:
            return None
        if isinstance(result[0], Exception):
            QMessageBox.warning(self, "원본 컴파일 실패", str(result[0])[-1200:])
            return None
        return result[0]

    def export_pdf(self):
        if not self._pdf:
            if self._log:
                self._show_log()
            else:
                QMessageBox.information(self, "PDF 저장", "최신 PDF가 준비되면 다시 시도해 주세요.")
            return
        version = self._version
        path, _ = QFileDialog.getSaveFileName(
            self, "PDF 저장", str(self._source[1].with_suffix(".pdf")), "PDF (*.pdf)")
        if not path:
            return
        if version != self._version or Path(path).suffix.lower() != ".pdf":
            QMessageBox.warning(self, "PDF 저장", "최신 문서와 .pdf 확장자를 확인해 주세요.")
            return
        data = self._original() if self.fast and self._workspace.optimized else self._pdf
        if not data or version != self._version:
            return
        file = QSaveFile(path)
        if not (file.open(QIODevice.WriteOnly) and file.write(data) == len(data) and file.commit()):
            QMessageBox.warning(self, "PDF 저장 실패", file.errorString())
