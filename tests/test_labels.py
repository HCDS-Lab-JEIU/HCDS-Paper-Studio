"""Compiler-produced label metadata remains paired to the current preview only."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from folio.preview import preview


class LabelTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.root / "main.tex"

    def test_parse(self):
        records = {
            Path("main.aux"): br"""\newlabel{fig:key with space}{{3}{iv}{A {nested} caption}{figure.3}{}}
\newlabel{not-plain}{{\macro x}{7}}
\newlabel{dup}{{5}{1}}
""",
            Path("chap/part.aux"): br"""\newlabel{fig:b}{{A.2b}{9}}
\newlabel{dup}{{1}{8}}
""",
            Path("main.out"): br"\newlabel{no}{{1}{8}}",
        }
        self.assertEqual(preview.compiled_labels(records),
                         {"fig:key with space": ("3", "iv"), "fig:b": ("A.2b", "9")})

    def test_versions(self):
        w = preview.Preview()
        self.addCleanup(w.shutdown)
        changes = []
        w.labelsChanged.connect(lambda: changes.append(w.labels))
        old = {"fig:key": ("2", "3")}
        with patch.object(w, "_display", return_value=True):
            w.update_source(self.root, self.main, {self.main: "one"})
            version = w._version
            w._complete(version, b"old", "", old)
            self.assertEqual(w.labels, old)
            w.update_source(self.root, self.main, {self.main: "two"})
            self.assertEqual(w.labels, {})
            w._complete(version, b"old", "", old)
            self.assertEqual(w.labels, {})
            w._complete(w._version, None, "error", old)
            self.assertEqual(w.labels, {})
            w.reset()
        self.assertEqual(changes, [old, {}, {}, {}])

    @unittest.skipUnless(os.getenv("FOLIO_TEST_TECTONIC"), "needs Tectonic")
    def test_hidden_preview_child_and_full_mode(self):
        (self.root/"part").mkdir()
        (self.root/"part/figure.tex").write_text(
            r"\begin{figure}\caption{Plot}\label{fig:plot}\end{figure}")
        w = preview.Preview()
        self.addCleanup(w.shutdown)
        for fast, counter in [(True, 2), (False, 4)]:
            text = (r"\documentclass{article}\begin{document}"
                    rf"\setcounter{{figure}}{{{counter}}}"
                    r"\include{part/figure}\end{document}")
            w.fast = fast
            w.update_source(self.root, self.main, {self.main: text})
            end = time.monotonic() + 30
            while not w._log and time.monotonic() < end:
                self.app.processEvents()
                time.sleep(.01)
            self.assertTrue(w._pdf, w._log)
            self.assertEqual(w.labels["fig:plot"], (str(counter + 1), "1"))
        self.assertFalse(list(self.root.rglob("*.aux")))

    @unittest.skipUnless(os.getenv("FOLIO_TEST_ACM"), "needs acmart")
    def test_acmart_bibliography_reuse(self):
        from tests.test_references import BIB, MAIN, PART
        self.main.write_bytes(MAIN)
        (self.root / "ref.bib").write_bytes(BIB)
        part = self.root / "Tables" / "part.tex"
        part.parent.mkdir()
        body = PART.decode() + r"\begin{figure}\caption{Example}\label{fig:acm}\end{figure}"
        ws = preview.Workspace()
        self.addCleanup(ws.close)
        cancel = threading.Event()
        ws.compile(self.root, self.main, {part: body}, cancel)
        self.assertEqual(ws.labels["fig:acm"][0], "1")
        first = ws.labels
        self.assertTrue(ws.references.files)
        _, log = ws.compile(self.root, self.main, {part: body + " A new line."}, cancel)
        self.assertNotIn("Running BibTeX", log)
        self.assertEqual(ws.labels["fig:acm"], first["fig:acm"])
