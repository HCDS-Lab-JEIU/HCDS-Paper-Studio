"""Exercise the panel, including restart and an optional real synthetic vision call."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QUrl
from PySide6.QtGui import QImage, QColor, QPainter
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QMessageBox
from folio.assistant.chat_images import normalize
from folio.assistant.chat_store import ChatStore
from folio.assistant.assistant_panel import AssistantPanel

def picture():
    im=QImage(200,160,QImage.Format_RGB32)
    im.fill(QColor('white'))
    pen=QPainter(im)
    pen.setBrush(QColor('red'))
    pen.drawEllipse(38,18,124,124)
    pen.end()
    return normalize(im,"figure.png")

class ConversationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.root=self.base/"Paper"
        self.panel=self.open()

    def open(self):
        p=AssistantPanel(QPlainTextEdit("Example text."))
        p.threads.store=ChatStore(self.base/"store.db")
        self.addCleanup(p.threads.store.close)
        self.addCleanup(p.stop_chat)
        p.reset(self.root/"main.tex",self.root)
        p.consent=True
        return p

    def test_restart_restore_and_reattach(self):
        p=self.panel
        p.tray.add(picture())
        p.compose.setPlainText("캡션 고쳐줘")
        with patch.object(p,"launch"):
            p.submit()
        p.respond(dict(message="수정 제안",edits=[dict(before="Example",after="Figure")],continuation=""))
        original=p.threads.session
        p.reset(self.root/"sections"/"part.tex",self.root)
        self.assertFalse(p.consent)
        self.assertIsNone(p.pending)
        self.assertEqual(p.threads.session,original)
        p.threads.new()
        other=p.threads.session
        self.assertFalse(p.threads.rows)
        p.threads.load(original)
        p.threads.store.close()
        q=self.open()
        self.assertEqual(q.threads.session,original)
        self.assertIn("캡션 고쳐줘",q.chat.toPlainText())
        self.assertIn("수정 제안",q.chat.toPlainText())
        self.assertEqual(q.threads.rows[1]["edits"][0]["after"],"Figure")
        self.assertIsNone(q.pending)
        image=q.threads.rows[0]["images"][0]
        with patch("folio.assistant.conversation.view_image",side_effect=lambda _,im,add:add(im)):
            q.threads.detail(QUrl("folio:img/"+str(image["id"])))
        self.assertEqual(q.tray.images[0]["name"],"figure.png")
        with patch.object(QMessageBox,"question",return_value=QMessageBox.Yes):
            q.threads.delete()
        self.assertEqual(q.threads.session,other)
        self.assertFalse(q.tray.images)

    def test_project_isolation_and_history(self):
        p=self.panel
        p.tray.add(picture())
        with patch.object(p,"launch"):
            p.submit()
        p.respond(dict(message="SECRET",edits=[],continuation=""))
        p.compose.setPlainText("continue")
        p.reset(self.base/"Another"/"main.tex")
        self.assertFalse(p.threads.context())
        self.assertFalse(p.compose.toPlainText())
        p.reset(self.root/"next.tex")
        self.assertEqual(p.compose.toPlainText(),"continue")
        p.consent=True
        with patch.object(p,"launch") as launch:
            p.submit()
            self.assertIn("SECRET",launch.call_args.args[0])
            self.assertEqual(p.outgoing[0]["data"],picture()["data"])
            p.action("grammar")
            self.assertNotIn("SECRET",launch.call_args.args[0])
            self.assertFalse(p.outgoing)

    def test_recall_after_restart_without_duplicating_uploads(self):
        p=self.panel
        p.threads.record('user','이 그림을 봐줘','main.tex',[picture()])
        image=p.threads.rows[-1]['images'][0]
        for i in range(9):
            p.threads.record('assistant',str(i),'main.tex')
        p.threads.store.close()
        q=self.open()
        q.compose.setPlainText("첫 번째 그림의 모양은?")
        self.assertFalse(q.tray.images)
        self.assertEqual(q.recall.selected[0]['id'],image['id'])
        with patch.object(q,"launch") as launch:
            q.submit()
            self.assertIn('"earlier": true',launch.call_args.args[0])
            self.assertEqual(q.outgoing[0]["data"],picture()["data"])
        records=q.threads.store.messages(q.threads.session)
        self.assertEqual(records[-1]['recalled'],[image['id']])
        self.assertEqual(sum(len(r['images']) for r in records),1)
        session=q.threads.session
        q.threads.new()
        self.assertFalse(q.recall.selected)
        q.threads.load(session)
        q.threads.store.set_recall_settings(session,True,{image['id']})
        q.threads.reload()
        self.assertFalse(q.recall.selected)

    @unittest.skipUnless(os.getenv("FOLIO_TEST_VISION"),"Optional real Codex restart test")
    def test_live_restart(self):
        # No color or shape in the saved text. Answer requires the stored pixels.
        p=self.panel
        p.threads.record("user","Remember this diagram.","main.tex",[picture()])
        p.threads.record("assistant","OK","main.tex")
        p.threads.store.close()
        q=self.open()
        q.compose.setPlainText("What shape and color did I show earlier? Answer in English.")
        q.submit()
        end=time.monotonic()+125
        while q.process and time.monotonic()<end:
            self.app.processEvents()
            time.sleep(.02)
        row=q.threads.rows[-1]
        self.assertEqual(row["role"],"assistant",row["text"])
        self.assertRegex(row["text"].lower(),"red|빨간|붉은")
        self.assertRegex(row["text"].lower(),"circle|원")

    def test_project_paths_and_consent(self):
        p=self.panel
        file=self.root/"Image"/"drawing.png"
        file.parent.mkdir(parents=True)
        file.write_bytes(picture()["data"])
        self.assertTrue(p.tray.add_file(file))
        self.assertEqual(p.tray.images[0]["name"],"Image/drawing.png")
        with patch.object(p,"allow",return_value=False), patch.object(p,"launch") as launch:
            p.submit()
            launch.assert_not_called()
            self.assertEqual(len(p.tray.images),1)
            self.assertFalse(p.threads.rows)
        with patch.object(p,"launch") as launch:
            p.submit()
            self.assertIn("Image/drawing.png",launch.call_args.args[0])
            self.assertNotIn(self.base.name,launch.call_args.args[0])

    def test_stale_reply_on_other_file(self):
        p=self.panel
        p.compose.setPlainText("edit")
        with patch.object(p,"launch"):
            p.submit()
        p.process=object()
        p.reset(self.root/"different.tex")
        p.process=None
        p.respond(dict(message="reply",edits=[dict(before="Example",after="Changed")],continuation=""))
        self.assertIn("reply",p.chat.toPlainText())
        self.assertIsNone(p.pending)
        self.assertEqual(p.threads.rows[1]["file"],"main.tex")

    @unittest.skipUnless(os.getenv("FOLIO_TEST_VISION"),"Optional real Codex synthetic image")
    def test_live(self):
        p=self.panel
        p.tray.add(picture())
        p.compose.setPlainText("Name the shape and color in English. Do not edit.")
        p.submit()
        p.reset(self.root/"different.tex")
        end=time.monotonic()+125
        while p.process and time.monotonic()<end:
            self.app.processEvents()
            time.sleep(.02)
        row=p.threads.rows[-1]
        self.assertEqual(row["role"],"assistant",row["text"])
        self.assertRegex(row["text"].lower(),"red|빨간|붉은")
        self.assertRegex(row["text"].lower(),"circle|원")
        self.assertEqual(row["file"],"main.tex")
