import os
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication

from folio.preview.preview import Workspace


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.root / "main.tex"
        self.main.write_text("disk")
        self.ws = Workspace()
        self.addCleanup(self.ws.close)
        self.cancel = threading.Event()

    def copy(self, overlays=None):
        return self.ws.snapshot(self.root, overlays or {}, self.cancel)

    def test_reuse_and_invalidate(self):
        part = self.root / "part.tex"
        part.write_text("section")
        src = self.copy({self.main: "edit one"})
        with patch("folio.preview.preview.shutil.copyfile", wraps=shutil.copyfile) as copy:
            self.assertEqual(self.copy({self.main: "edit two"}), src)
            self.assertEqual(copy.call_count, 0)
        self.assertEqual((src / self.main.name).read_text(), "edit two")
        new = part.with_suffix(".new")
        new.write_text("updated")
        new.replace(part)
        self.copy()
        self.assertEqual((src / self.main.name).read_text(), "disk")
        self.assertEqual((src / part.name).read_text(), "updated")
        (src / "unexpected.aux").touch()
        self.copy()
        self.assertFalse((src / "unexpected.aux").exists())
        overlay = self.root / "nested" / "new.tex"
        self.copy({overlay: "draft"})
        part.unlink()
        self.copy()
        self.assertEqual(list(src.iterdir()), [src / self.main.name])

    def test_partial_copy_and_cancellation(self):
        self.copy()
        (self.root / "new.tex").touch()
        self.cancel.set()
        with self.assertRaises(InterruptedError):
            self.copy()
        self.cancel.clear()
        with patch("folio.preview.preview.shutil.copyfile", side_effect=OSError):
            with self.assertRaises(OSError):
                self.copy()
        self.assertIsNone(self.ws.temp)
        self.assertEqual((self.copy() / self.main.name).read_text(), "disk")

    @unittest.skipUnless(os.getenv("FOLIO_TEST_TECTONIC"), "Optional real Tectonic compile")
    def test_aux_reuse_and_rerun(self):
        app = QApplication.instance() or QApplication([])

        def run(body):
            doc = r"\documentclass{article}\begin{document}" + body + r"\end{document}"
            data, log = self.ws.compile(self.root, self.main, {self.main: doc}, self.cancel)
            buf = QBuffer()
            buf.setData(data)
            buf.open(QIODevice.ReadOnly)
            pdf = QPdfDocument(None)
            pdf.load(buf)
            pages = [pdf.getAllText(i).text() for i in range(pdf.pageCount())]
            pdf.close()
            return pages, log

        body = r"\section{First}\label{a}Page \pageref{a}"
        run(body)
        self.assertIsNotNone(self.ws.aux)
        pages, log = run(body + " Updated")
        self.assertIn("Updated", pages[0])
        self.assertNotIn("Rerunning TeX", log)
        pages, log = run(r"Cover\newpage " + body)
        self.assertEqual(len(pages), 2)
        self.assertIn("Page 2", pages[1])
        self.assertIn("Rerunning TeX", log)
        with self.assertRaises(RuntimeError):
            run(r"\undefinedcommand")
        self.assertIsNone(self.ws.aux)
        self.assertEqual(len(run(body)[0]), 1)
        self.assertEqual(list(self.root.iterdir()), [self.main])
