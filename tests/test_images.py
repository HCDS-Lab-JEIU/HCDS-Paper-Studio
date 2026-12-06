from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QMimeData, QPointF, QSize, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QImage, QPainter, QPdfWriter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QWidget, QDialog

from folio.assistant import chat_images as ci


class ImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = QImage(40, 30, QImage.Format_ARGB32)
        self.source.fill(Qt.blue)
        self.source.setText("private", "secret")
        self.window = QWidget()
        self.edit = QPlainTextEdit(self.window)
        self.tray = ci.ImageTray(self.edit)
        self.tray.attach_button.setParent(self.window)
        self.addCleanup(self.window.close)

    def test_formats_strip_and_resize(self):
        for ext in (".png", ".jpg", ".webp"):
            name = self.root / ("그림" + ext)
            self.assertTrue(self.source.save(str(name)))
            data = ci.from_file(name)
            self.assertEqual(data["name"], name.name)
            clean = ci._stored(data)
            self.assertEqual(clean.size(), self.source.size())
            self.assertEqual(clean.textKeys(), [])
        im = self.source.scaled(2200, 1100)
        im.fill(Qt.transparent)
        result = ci._stored(ci.normalize(im, "test"))
        self.assertEqual(result.size(), QSize(2048, 1024))
        self.assertEqual(result.pixelColor(0, 0).name(), "#ffffff")

    def test_reject_bad_input_and_limits(self):
        file = self.root / "x.png"
        file.write_text("not a png image")
        for path in (file, self.root / "x.svg"):
            with self.assertRaises(ValueError):
                ci.from_file(path)
        self.source.save(str(file))
        with patch.object(ci, "MAX_FILE", 1), self.assertRaises(ValueError):
            ci.from_file(file)
        with patch.object(ci, "MAX_PIXELS", 10), self.assertRaises(ValueError):
            ci.from_file(file)
        item = ci.from_file(file)
        with patch.object(ci.QMessageBox, "warning"):
            with patch.object(ci, "MAX_TOTAL", 1):
                self.assertFalse(self.tray.add(item))
            for _ in range(4):
                self.assertTrue(self.tray.add(item))
            self.assertFalse(self.tray.add(item))
            self.tray._remove(1)
            self.assertEqual(self.tray.row.count(), 3)
            self.tray.clear()
            self.assertTrue(self.tray.isHidden())

    def test_paste_drop_reuse(self):
        mime = QMimeData()
        mime.setImageData(self.source)
        # Do not overwrite the real OS clipboard.
        with patch.object(QApplication, "clipboard") as clipboard:
            clipboard.return_value.mimeData.return_value = mime
            QTest.keyClick(self.edit, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual(len(self.tray.images), 1)
        file = self.root / "plot.png"
        self.source.save(str(file))
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(file))])
        for event in (
            QDragEnterEvent(QPointF(1, 1), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier),
            QDropEvent(QPointF(1, 1), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier),
        ):
            QApplication.sendEvent(self.edit.viewport(), event)
            self.assertTrue(event.isAccepted())
        self.assertEqual(self.edit.toPlainText(), "")
        self.assertEqual(self.tray.images[-1]["name"], "plot.png")
        image = self.tray.images[-1]
        self.tray.clear()
        with patch.object(QDialog, "exec", return_value=True):
            ci.view_image(self.window, image, self.tray.add)
        self.assertEqual(self.tray.images[0], image)

    def test_pdf_single_page_only(self):
        for pages in (1, 2):
            file = self.root / "plot.pdf"
            pdf = QPdfWriter(str(file))
            p = QPainter(pdf)
            p.drawImage(0, 0, self.source)
            if pages > 1:
                pdf.newPage()
            p.end()
            del p, pdf
            if pages == 1:
                self.assertEqual(ci._stored(ci.from_file(file)).height(), 2048)
            else:
                with self.assertRaises(ValueError):
                    ci.from_file(file)
