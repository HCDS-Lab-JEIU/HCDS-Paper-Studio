import tempfile
import unittest
from unittest.mock import patch
from folio.window import *
from folio.assistant.chat_store import ChatStore


class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.main = self.root/"main.tex"
        self.second = self.root/"part.tex"
        self.main.write_bytes(b"\\input{part}\r\n")
        self.second.write_bytes("예제".encode("utf-8-sig"))
        settings = QSettings(str(self.root/"test.ini"),QSettings.IniFormat)
        self.w = Window(settings)
        self.w.ai.threads.store=ChatStore(":memory:")
        self.assertTrue(self.w.project(self.root,confirmed=True))
        self.e = self.w.editor

    def tearDown(self):
        self.w.settings.sync()
        with patch.object(self.w,"leave",return_value=True):
            self.w.close()
        self.tmp.cleanup()

    def test_file_tabs_keep_cursor_and_undo(self):
        self.e.insertPlainText("Draft")
        self.w.open_file(self.second)
        self.assertEqual(self.w.files.count(),2)
        self.assertIn("●",self.w.files.tabText(0))
        self.w.cycle_file(1)
        self.assertEqual(self.w.path,self.main)
        self.assertEqual(self.e.textCursor().position(),5)
        self.e.undo()
        self.assertNotIn("●",self.w.files.tabText(0))
        self.assertFalse(self.w.dirty())
        self.w.project(self.root,confirmed=True)
        self.assertEqual(self.w.files.count(),1)
        self.assertTrue(self.w.files.tabButton(0,QTabBar.RightSide).isHidden())

    def test_close_inactive_tab_saves_only_that_file(self):
        self.e.insertPlainText("Draft")
        self.w.open_file(self.second)
        self.e.insertPlainText("Pending")
        with patch.object(Msg,"question",return_value=Msg.Cancel):
            self.w.close_file(0)
        self.assertEqual(self.w.files.count(),2)
        with patch.object(Msg,"question",return_value=Msg.Save):
            self.w.close_file(0)
        self.assertEqual(self.w.path,self.second)
        self.assertEqual(self.w.files.tabData(0),self.second)
        self.assertEqual(self.w.dirty(),[self.second])
        self.assertTrue(self.main.read_bytes().startswith(b"Draft"))
        self.assertNotIn(b"Pending",self.second.read_bytes())
        self.w.close_file(0)
        self.assertEqual(self.w.files.count(),1)

    def test_close_active_tab_checks_external_edits(self):
        self.w.open_file(self.second)
        self.e.insertPlainText("Draft")
        self.second.write_bytes(b"external edit")
        with patch.object(Msg,"question",return_value=Msg.Save),patch.object(self.w,"error") as error:
            self.w.close_file(1)
            error.assert_called_once()
        self.assertEqual(self.w.path,self.second)
        self.assertEqual(self.w.dirty(),[self.second])
        with patch.object(Msg,"question",return_value=Msg.Discard):
            self.w.close_file(1)
        self.assertEqual(self.w.path,self.main)
        self.assertNotIn(self.second,self.w.preview._source[2])
        self.w.open_file(self.second)
        self.assertEqual(self.e.toPlainText(),"external edit")

    @unittest.skipUnless(os.getenv("FOLIO_TEST_TECTONIC"), "Real SyncTeX compile")
    def test_synctex_roundtrip(self):
        from folio.preview.preview import Workspace
        from PySide6.QtCore import QPointF
        from PySide6.QtTest import QTest
        import threading
        self.main.write_text("\\documentclass{article}\n\\usepackage{amsmath}\n\\begin{document}\n\\input{part}\n\\end{document}")
        self.second.write_text("Same sentence here.\n\nSame sentence here.\n\\[\nx^2=y\n\\]\n"
                               "\\newpage\nSame sentence here.\n\\[\nx^2=y\n\\]\n"
                               "Repeat me. Repeat me. Repeat me.\n\n"
                               "\\begin{align*}\nx&=y\\\\\nx&=y\n\\end{align*}\n")
        self.w.project(self.root,confirmed=True)
        panel=self.w.preview
        panel._timer.stop()
        work=Workspace()
        self.addCleanup(work.close)
        data,log=work.compile(self.root,self.main,{},threading.Event())
        with patch.object(panel,"_cache_path",return_value=self.root/"cached.pdf"):
            panel._complete(panel._version,data,log)
            panel.reset()
            panel.update_source(self.root,self.main,{})
            panel._timer.stop()
        self.w.show()
        QTest.qWait(100)
        view=panel.view
        self.w.open_file(self.second)
        for line,page in [(1,0),(3,0),(5,0),(8,1),(10,1)]:
            cursor=self.e.document().findBlockByNumber(line-1).position()
            self.e.paragraphClicked.emit(cursor)
            self.assertIn(page,view.marks)
            l,b,r,t=max(view.marks[page],key=lambda rect:rect[2]-rect[0])
            _,x,y,s,h=list(view.pages())[page]
            point=QPointF(x+(l+r)*s/2,y+(h-(t+b)/2)*s).toPoint()
            self.w.open_file(self.main)
            QTest.mouseDClick(view.viewport(),Qt.LeftButton,pos=point)
            self.assertEqual(self.w.path,self.second)
            self.assertEqual(self.e.textCursor().blockNumber()+1,line)
        rows=[r for r in view.sync()[1] if r.file=="part.tex" and r.line==12]
        columns=view.columns(rows,"Repeat me. Repeat me. Repeat me.")
        for offset in (0,11,22):
            self.e.paragraphClicked.emit(self.e.document().findBlockByNumber(11).position()+offset)
            _,(page,_),px,py=next(c for c in columns if c[0]==offset)
            _,x,y,s,h=list(view.pages())[page]
            QTest.mouseDClick(view.viewport(),Qt.LeftButton,pos=QPointF(x+px*s,y+py*s).toPoint())
            self.assertEqual(self.e.textCursor().positionInBlock(),offset)
        group=[r for r in view.sync()[1] if r.file=="part.tex" and 14<=r.line<=17]
        rows=syncmap.math_rows(self.e.toPlainText(),14,17,group)
        for line in (15,16):
            self.e.paragraphClicked.emit(self.e.document().findBlockByNumber(line-1).position())
            r=next(r for r in group if rows.get(r,r.line)==line)
            _,x,y,s,h=list(view.pages())[r.page]
            point=QPointF(x+(r.left+r.right)*s/2,y+(r.top+r.bottom)*s/2).toPoint()
            QTest.mouseDClick(view.viewport(),Qt.LeftButton,pos=point)
            self.assertEqual(self.e.textCursor().blockNumber()+1,line)

    def test_trust(self):
        self.w.forget_trust()
        with patch.object(Msg,"question",return_value=Msg.Yes) as prompt:
            self.assertTrue(self.w.project(self.root))
            self.w.settings=QSettings(str(self.root/"test.ini"),QSettings.IniFormat)
            self.assertTrue(self.w.project(self.root))
            prompt.assert_called_once()
            self.w.forget_trust()
            prompt.return_value=Msg.No
            self.assertFalse(self.w.project(self.root))

    def test_inverse(self):
        self.second.write_text("😀\n한글 \\emph{문단} 위치입니다.",encoding="utf-8")
        self.w.preview.jump.emit("한글 ","문단 위치입니다.")
        self.assertEqual(self.w.path,self.second)
        self.assertEqual(self.e.textCursor().position(),12)

    def test_switch_save_and_undo(self):
        self.e.insertPlainText("a ")
        self.w.open_file(self.second)
        self.e.insertPlainText("b ")
        self.assertEqual(set(self.w.preview._source[2]),{self.main,self.second})
        version=self.w.preview._version
        self.w.open_file(self.main)
        self.assertEqual(self.e.textCursor().position(),2)
        self.assertTrue(self.w.save_all())
        self.assertEqual(self.w.preview._version,version)
        self.assertEqual(self.w.preview._source[2],{})
        self.assertEqual(self.main.read_bytes(),b"a \\input{part}\r\n")
        self.assertEqual(self.second.read_bytes(),"b 예제".encode("utf-8-sig"))
        self.e.undo()
        self.assertEqual(self.w.dirty(),[self.main])
        self.assertEqual(self.e.toPlainText(),"\\input{part}\n")

    def test_external_change(self):
        self.e.insertPlainText("mine")
        self.main.write_bytes(b"theirs")
        with patch.object(self.w,"error"):
            self.assertFalse(self.w.save_all())
        self.assertEqual(self.main.read_bytes(),b"theirs")
        self.assertIn("mine",self.e.toPlainText())

    def test_resume_agent_view(self):
        self.w.open_file(self.second)
        self.w.mode("ai")
        self.w.close()
        window=Window(self.w.settings)
        window.ai.threads.store=ChatStore(":memory:")
        try:
            window.project(self.root,confirmed=True)
            self.assertEqual(window.path,self.second)
            self.assertTrue(window.tabs["ai"].isChecked())
            self.assertFalse(window.ai.consent)
        finally:
            window.close()

    def test_replace(self):
        self.e.insertPlainText("글 글 글")
        self.w.find.setText("글")
        self.w.replace.setText("글자")
        self.w.replace_all()
        self.assertEqual(self.e.toPlainText().count("글자"),3)
        self.e.undo()
        self.assertEqual(self.e.toPlainText().count("글자"),0)
