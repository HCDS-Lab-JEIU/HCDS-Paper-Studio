import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from folio.paper.references import ReferenceCache


MAIN = br"""\documentclass[acmtog,anonymous,review]{acmart}
\begin{document}
\title{Test}
\author{Anon}
\maketitle
\section{Intro}
Hello \cite{a} on page \pageref{test}
\include{Tables/part}
\bibliographystyle{ACM-Reference-Format}
\bibliography{ref}
\end{document}
"""
BIB = b"""@article{a,author={Alice Smith},title={Original},journal={Test},year={2010}}
@article{b,author={Bob Smith},title={Replacement},journal={Test},year={2011}}
"""
PART = br"\section{Test}\label{test} More text."


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.root / "main.tex"
        self.bib = self.root / "ref.bib"
        self.part = self.root / "Tables/part.tex"
        self.part.parent.mkdir()
        self.part.write_bytes(PART)
        self.bib.write_bytes(BIB)
        self.main.write_bytes(MAIN)
        self.cache = ReferenceCache()
        self.calls = []
        self.extra = b""

    def mock(self, exe, tex, cancel, keep, collect):
        fast = br"\patchcmd" in tex.read_bytes()
        self.calls.append(fast)
        collect[Path("main.aux")] = b"\n".join([
            br"\citation{a}", br"\@input{Tables/part.aux}", br"\bibstyle{ACM-Reference-Format}",
            br"\@gobble{ref}" if fast else br"\bibdata{ref}", br"\bibcite{a}{1}"])
        collect[Path("Tables/part.aux")] = self.extra
        if not fast:
            collect[Path("main.bbl")] = b"references"
        return b"fast" if fast else b"full", "", None

    def build(self, render=None, exe=None):
        original = self.main.read_bytes()
        try:
            return self.cache.render(self.root, Path("main.tex"), exe, threading.Event(),
                                     render or self.mock)
        finally:
            self.assertEqual(original, self.main.read_bytes())
            self.assertFalse(list(self.root.rglob("*.aux")))
            self.assertFalse((self.root/"main.bbl").exists())

    def test_reuse_and_invalidation(self):
        self.build()
        self.part.write_bytes(PART + b" Edited.")
        self.build()
        self.bib.write_bytes(BIB.replace(b"Alice", b"Grace"))
        self.build()
        self.main.write_bytes(MAIN.replace(br"\cite{a}", br"\cite{b}"))
        self.build()
        self.assertEqual(self.calls, [False, True, False, False])

    def test_post_check_nested_dynamic_citation(self):
        self.build()
        self.extra = br"\citation{unexpected}"
        self.assertEqual(self.build()[0], b"full")
        self.assertEqual(self.calls, [False, True, False])

    def test_cleanup_after_failure(self):
        self.build()
        def fail(*args, **kwargs):
            raise InterruptedError
        with self.assertRaises(InterruptedError):
            self.build(fail)
        self.main.write_bytes(MAIN.replace(b"Hello", b"{Hello"))
        def broken(*args, **kwargs):
            raise RuntimeError("Missing brace")
        with self.assertRaises(RuntimeError):
            self.build(broken)
        self.main.write_bytes(MAIN)
        self.build()
        self.assertEqual(self.calls, [False, True])

    @unittest.skipUnless(os.getenv("FOLIO_TEST_ACM"), "requires Tectonic+acmart")
    def test_engine(self):
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtPdf import QPdfDocument
        from folio.preview.preview import _render, tectonic_path

        def compile():
            pdf, log = self.build(_render, tectonic_path())
            buffer = QBuffer()
            buffer.setData(pdf)
            buffer.open(QIODevice.ReadOnly)
            doc = QPdfDocument()
            doc.load(buffer)
            text = " ".join(doc.getAllText(i).text() for i in range(doc.pageCount()))
            doc.close()
            return log, text

        self.assertIn("Original", compile()[1])
        self.part.write_bytes(PART + b" Edited.")
        log, text = compile()
        self.assertNotIn("Running BibTeX", log)
        self.assertIn("Edited", text)
        self.assertIn("Original", text)
        self.main.write_bytes(MAIN.replace(br"\cite{a}", br"\cite{b}"))
        log, text = compile()
        self.assertIn("Replacement", text)
        self.assertNotIn("Original", text)
