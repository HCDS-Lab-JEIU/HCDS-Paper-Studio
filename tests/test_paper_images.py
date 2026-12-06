import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase, QImage, QPdfWriter, QPainter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication

from folio.paper.paper_images import render


class ManuscriptImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        if Path("C:/Windows/Fonts/arial.ttf").exists():
            font = QFontDatabase.addApplicationFont("C:/Windows/Fonts/arial.ttf")
            cls.addClassCleanup(QFontDatabase.removeApplicationFont, font)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "paper"
        self.root.mkdir()
        self.figure = dict(number="3", verified=True, page="1", images=[], caption="Diagram")

    def image(self, folder, name, color):
        im = QImage(100, 40, QImage.Format_RGB32)
        im.fill(color)
        im.setText("private", "notes")
        self.assertTrue(im.save(str(folder / name)))

    def pdf(self, text):
        file = self.root / "fig.pdf"
        writer = QPdfWriter(str(file))
        painter = QPainter(writer)
        painter.setFont(QFont("Arial",12))
        painter.drawText(120, 720, text)
        painter.end()
        del writer
        pdf = QPdfDocument(None)
        pdf.load(str(file))
        self.addCleanup(pdf.close)
        return pdf

    def test_single_and_panels(self):
        self.image(self.root, 'a.png', Qt.red)
        self.image(self.root, 'b.png', Qt.blue)
        self.figure["images"]=['a.png']
        single = render(self.root,self.figure)
        self.assertEqual(single['kind'],'asset')
        self.assertIn('Figure 3', single['name'])
        im=QImage.fromData(single['data'])
        self.assertEqual(im.textKeys(),[])
        self.figure["images"].append("b.png")
        panels=render(self.root,self.figure)
        self.assertEqual(panels['kind'],'panels')
        im=QImage.fromData(panels['data'])
        self.assertEqual(im.pixelColor(0,0).name(),'#ff0000')
        self.assertEqual(im.pixelColor(im.width()-1, im.height()-1).name(),'#0000ff')
        self.assertLessEqual(max(im.width(),im.height()),2048)

    def test_asset_path_restrictions(self):
        self.image(self.root.parent,'outside.png',Qt.red)
        for name in ['../outside.png',str(self.root.parent/'outside.png'),
                     r'..\outside.png',r'\\server\outside.png','.git/test.png','test.txt:input.png']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                render(self.root, dict(self.figure,images=[name]))

    def test_pdf_asset_and_inline_page(self):
        pdf=self.pdf('Fig. 3. Diagram')
        self.assertEqual(render(self.root,dict(self.figure,images=['fig.pdf']))['kind'],'asset')
        item=render(self.root,self.figure,pdf)
        self.assertEqual(item['kind'],'page')
        self.assertIn('PDF page 1',item['name'])
        self.assertFalse(QImage.fromData(item['data']).isNull())
        for update in [dict(number="2"),dict(verified=False),dict(page="2")]:
            with self.subTest(update=update), self.assertRaises(ValueError):
                render(self.root,dict(self.figure,**update),pdf)

    def test_does_not_send_uncropped_original(self):
        self.image(self.root,'private.png',Qt.red)
        pdf=self.pdf("Figure 3: Diagram")
        fig=dict(self.figure,images=['private.png'], needs_page=True)
        self.assertEqual(render(self.root,fig,pdf)['kind'],'page')
        with self.assertRaises(ValueError):
            render(self.root,fig)

    def test_other_caption(self):
        pdf=self.pdf('Fig. 30. Diagram')
        with self.assertRaises(ValueError):
            render(self.root,self.figure,pdf)

    def test_mention_alone_is_insufficient(self):
        pdf=self.pdf('Figure 3 is shown on the next page.')
        with self.assertRaises(ValueError):
            render(self.root,self.figure,pdf)
