import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QBuffer, QIODevice, QPointF, Qt
from PySide6.QtGui import QPainter, QPdfWriter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from folio.preview import preview


class PreviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.main = self.root / "main.tex"
        self.main.write_text("original")

    def test_restore_saved_preview_per_main(self):
        app = QApplication.instance() or QApplication([])
        with patch.object(preview.QStandardPaths, "writableLocation", return_value=str(self.root)):
            widget = preview.Preview()
            self.addCleanup(widget.shutdown)
            widget.update_source(self.root, self.main, {self.main: "edit"})
            widget._timer.stop()
            widget._complete(widget._version, self.sample_pdf(), "")
            self.assertFalse(widget._cache_path().exists())
            widget.saved(self.main, "edit")
            reopened = preview.Preview()
            self.addCleanup(reopened.shutdown)
            reopened.update_source(self.root, self.main, {})
            self.assertGreater(reopened.doc.pageCount(), 0)
            self.assertIsNone(reopened._pdf)
            self.assertTrue(reopened._timer.isActive())
            reopened.update_source(self.root, self.root / "other.tex", {})
            self.assertEqual(reopened.doc.pageCount(), 0)

    def test_pdf_double_click(self):
        app = QApplication.instance() or QApplication([])
        widget = preview.Preview()
        self.addCleanup(widget.shutdown)
        self.addCleanup(widget.close)
        widget.resize(700,600)
        # Offscreen Qt may draw glyph outlines without extractable text.
        widget._display(b"""%PDF-1.4
1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj
2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj
3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842]
/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj
4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj
5 0 obj << /Length 35 >> stream
BT /F1 12 Tf 100 742 Td (test) Tj ET
endstream
endobj
trailer << /Root 1 0 R /Size 6 >>
%%EOF""")
        widget.show()
        hits=[]
        widget.jump.connect(lambda a,b:hits.append(a+b))
        viewport=widget.view.viewport()
        for zoom in (0,1.2):
            widget._zoom(zoom)
            QTest.qWait(200)
            image=viewport.grab().toImage()
            pixel=next((x,y) for y in range(image.height()) for x in range(image.width())
                       if image.pixelColor(x,y).lightness()<110)
            point=(QPointF(*pixel)/image.devicePixelRatio()).toPoint()
            QTest.mouseClick(viewport,Qt.LeftButton,pos=point)
            full=widget.view.marks[0][0]
            QTest.mousePress(viewport,Qt.LeftButton,pos=point)
            end=point+QPointF(7,0).toPoint()
            QTest.mouseMove(viewport,end)
            QTest.mouseRelease(viewport,Qt.LeftButton,pos=end)
            self.assertLess(widget.view.marks[0][0][2],full[2])
            QTest.mouseDClick(viewport,Qt.LeftButton,pos=point)
        self.assertEqual(hits,["test","test"])
        widget.view.verticalScrollBar().setValue(500)
        widget.view.forward("test",2)
        self.assertEqual(widget.view.verticalScrollBar().value(),0)
        self.assertTrue(widget.view.timer.isActive())
        self.assertTrue(widget.view.marks)
        widget.view.timer.start(1)
        for _ in range(50):
            if not widget.view.marks:
                break
            QTest.qWait(20)
        self.assertFalse(widget.view.marks)

    def test_dependencies(self):
        doc = r"""% \input{comment}
\documentclass{article}\input{section}
\bibliography{book,article}
\graphicspath{{img/}}
\includegraphics[width=1cm]{plot}
\input{../outside}
"""
        overlays = {self.main: doc, self.root / "section.tex": r"\input{main}"}
        (self.root / "img").mkdir()
        (self.root / "img" / "plot.png").touch()
        rows = preview.dependencies(self.root, self.main, overlays)
        self.assertEqual([x[0].name for x in rows],
                         ["main.tex", "section.tex", "main.tex", "book.bib", "article.bib", "plot.png"])
        self.assertTrue(rows[2][5])
        self.assertFalse(rows[3][4])

    def test_snapshot(self):
        (self.root / ".git").mkdir()
        (self.root / "main.aux").touch()
        dest = self.root / "build" / "src"
        preview._snapshot(self.root, dest, {self.main: "edited"}, threading.Event())
        self.assertEqual([f.name for f in dest.iterdir()], ["main.tex"])
        self.assertEqual((dest / "main.tex").read_text(), "edited")
        self.assertEqual(self.main.read_text(), "original")
        with self.assertRaises(ValueError):
            preview._snapshot(self.root, dest, {self.root.parent / "bad.tex": ""}, threading.Event())

    @unittest.skipUnless(os.getenv("FOLIO_TEST_TECTONIC"), "Optional real Tectonic compile")
    def test_engine(self):
        overlays = {self.main: r"\documentclass{article}\begin{document}\input{sub}\end{document}",
                    self.root / "sub.tex": "Hello"}
        self.assertTrue(preview.compile_pdf(self.root, self.main, overlays).startswith(b"%PDF"))
        overlays[self.root / "sub.tex"] = r"\undefinedcommand"
        with self.assertRaises(RuntimeError):
            preview.compile_pdf(self.root, self.main, overlays)
        self.assertEqual(list(self.root.iterdir()), [self.main])

    def sample_pdf(self):
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        writer = QPdfWriter(buffer)
        painter = QPainter(writer)
        painter.drawText(1500, 1500, "test")
        painter.end()
        return bytes(buffer.data())

    def test_coalesce_without_cancelling(self):
        app = QApplication.instance() or QApplication([])
        widget = preview.Preview()
        self.addCleanup(widget.shutdown)
        data = self.sample_pdf()
        started, finish, latest = [threading.Event() for _ in range(3)]
        calls = []

        def run(root, main, overlays, cancel):
            calls.append(overlays[main])
            started.set()
            (finish if len(calls)==1 else latest).wait(3)
            return data, "OK"

        def wait_for(predicate):
            deadline=time.monotonic()+2
            while not predicate() and time.monotonic()<deadline:
                app.processEvents()
                time.sleep(.005)
            self.assertTrue(predicate())

        with patch.object(widget._workspace,"compile",side_effect=run):
            widget.update_source(self.root,self.main,{self.main:"a"})
            wait_for(started.is_set)
            for text in ("b","c","d"):
                widget.update_source(self.root,self.main,{self.main:text})
            wait_for(lambda:not widget._timer.isActive())
            self.assertFalse(widget._cancel.is_set())
            finish.set()
            wait_for(lambda:widget.doc.pageCount()==1)
            self.assertIsNone(widget._pdf)  # previous result is display-only
            latest.set()
            wait_for(lambda:widget._pdf==data)
            self.assertEqual(calls,["a","d"])
            widget.update_source(self.root,self.main,{self.main:"d"})
            self.assertEqual(widget._pdf,data)

    def test_reset_rejects_previous_project(self):
        app = QApplication.instance() or QApplication([])
        widget = preview.Preview()
        self.addCleanup(widget.shutdown)
        widget.update_source(self.root,self.main,{})
        version=widget._version
        widget.update_source(self.root,self.root/"other.tex",{})
        widget._complete(version,self.sample_pdf(),"")
        self.assertIsNone(widget._pdf)
        self.assertEqual(widget.doc.pageCount(),0)

    def test_optimized_export_rebuilds_from_originals(self):
        app = QApplication.instance() or QApplication([])
        widget = preview.Preview()
        self.addCleanup(widget.shutdown)
        widget._source=(self.root,self.main,{self.main:"unsaved"})
        widget._pdf=b"fast preview"
        widget._workspace.optimized=True
        export=self.root/"export.pdf"
        with patch.object(preview.QFileDialog, "getSaveFileName",return_value=(str(export),"")), \
             patch("folio.preview.preview._compile",return_value=(b"full output","")) as compile:
            widget.export_pdf()
            self.assertEqual(compile.call_args.args[:3],widget._source)
            self.assertEqual(len(compile.call_args.args),4)
        self.assertEqual(export.read_bytes(),b"full output")
        self.assertEqual(widget._pdf,b"fast preview")

    def test_view(self):
        app = QApplication.instance() or QApplication([])
        data = self.sample_pdf()
        widget = preview.Preview()
        self.addCleanup(widget.close)
        self.addCleanup(widget.shutdown)
        widget.resize(570, 750)
        widget.show()
        with patch("folio.preview.preview._compile", return_value=(data, "OK")) as compiler:
            for text in ["a", "b", "c"]:
                widget.update_source(self.root, self.main, {self.main: text})
            deadline = time.monotonic() + 4
            while not widget._pdf and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.01)
            self.assertEqual(widget._pdf, data)
            compiler.assert_called_once()
        widget.plus.click()
        self.assertIn("%", widget.fit.text())
        export = self.root / "copy.pdf"
        with patch.object(preview.QFileDialog, "getSaveFileName", return_value=(str(export), "")):
            widget.export_pdf()
        self.assertEqual(export.read_bytes(), data)
        widget.set_mode("graph")
        app.processEvents()
        clicked = []
        widget.openFile.connect(clicked.append)
        QTest.mouseClick(widget.graph.viewport(), Qt.LeftButton, pos=widget.graph.mapFromScene(QPointF(28, 16)))
        self.assertEqual(clicked, [self.main])
        widget.refresh(1000)
        self.assertIsNone(widget._pdf)
        widget._complete(widget._version, None, "error")
        self.assertEqual(widget.doc.pageCount(), 1)
        self.assertIn("오류", widget.status.text())


if __name__ == "__main__":
    unittest.main()
