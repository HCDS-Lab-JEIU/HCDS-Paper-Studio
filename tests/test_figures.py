import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from folio.paper import figures
from folio.preview.preview import Workspace, compile_pdf


@unittest.skipIf(figures.Image is None, "Pillow is optional")
class FigureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.image = self.root / "sample.png"
        self.main = self.root / "main.tex"
        self.cancel = threading.Event()
        self.cache = figures.FigureCache()
        self.draw((180, 0, 0, 128))

    def draw(self, color, **options):
        image = figures.Image.new("RGBA", (640, 480), color)
        image.paste((0, 0, 200, 255), (0, 0, 320, 240))
        image.save(self.image, dpi=(300, 300), **options)

    def prepare(self, source):
        stat = self.image.stat()
        inputs = {
            Path("sample.png"): (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns),
            Path("main.tex"): source,
        }
        count = self.cache.prepare(self.root, inputs, Path("main.tex"), self.cancel)
        return count, inputs

    def test_shared_proxy_and_replacement(self):
        command = r"\includegraphics[width=3cm]{sample.png}"
        count, first = self.prepare(command * 2)
        self.assertEqual(count, 1)
        proxy, = [key for key in first if key.suffix == ".pdf"]
        self.assertIn(b"/Width 640 /Height 480", first[proxy])
        self.assertIn(b"/SMask", first[proxy])
        self.assertEqual(first[Path("main.tex")].count(proxy.name), 2)
        with patch.object(figures, "_convert", side_effect=AssertionError("redundant conversion")):
            _, second = self.prepare("new text " + command)
        self.assertIs(second[proxy], first[proxy])
        self.draw((18, 128, 0, 255))
        _, third = self.prepare(command)
        self.assertNotEqual(first[proxy], third[proxy])
        self.assertNotIn(b"/SMask", third[proxy])
        self.assertFalse((self.root / proxy).exists())

    def test_unsupported_paths_and_metadata(self):
        for source in (r"\includegraphics{../sample.png}", r"\includegraphics{\path/sample.png}",
                       r"% \includegraphics{sample.png}", r"\verb|\includegraphics{sample.png}|",
                       r"\includegraphics[type=png]{sample.png}"):
            self.assertEqual(self.prepare(source)[0], 0)
        self.draw((50, 30, 80, 128), icc_profile=b"custom profile")
        self.assertEqual(self.prepare(r"\includegraphics{sample.png}")[0], 0)

    @unittest.skipUnless(os.getenv("FOLIO_TEST_TECTONIC"), "requires Tectonic")
    def test_native_dimensions_and_alpha_match(self):
        from PySide6.QtCore import QBuffer, QIODevice, QSize
        from PySide6.QtPdf import QPdfDocument
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])

        def render(data):
            buffer = QBuffer()
            buffer.setData(data)
            buffer.open(QIODevice.ReadOnly)
            doc = QPdfDocument()
            doc.load(buffer)
            self.assertEqual(doc.pageCount(), 1)
            text = doc.getAllText(0).text()
            pixels = doc.render(0, QSize(612, 792))
            doc.close()
            return text, pixels

        source = (r"\documentclass{article}\usepackage{graphicx}\newsavebox{\sample}"
                  r"\begin{document}\sbox{\sample}{\includegraphics{sample.png}}"
                  r"\the\wd\sample{} by \the\ht\sample\par\usebox{\sample}\end{document}")
        self.main.write_text(source, encoding="utf-8")
        full = compile_pdf(self.root, self.main, {})
        workspace = Workspace()
        self.addCleanup(workspace.close)
        fast, _ = workspace.compile(self.root, self.main, {}, self.cancel)
        self.assertTrue(workspace.optimized)
        self.assertEqual(render(fast), render(full))
        self.assertEqual(self.main.read_text(encoding="utf-8"), source)
