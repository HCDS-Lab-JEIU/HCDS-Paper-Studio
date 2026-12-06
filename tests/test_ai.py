"""Offline tests, using synthetic replies only."""
import os
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QPlainTextEdit
from PySide6.QtGui import QTextCursor
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from folio.assistant.assistant_panel import AssistantPanel, patches
from folio.assistant.chat_store import ChatStore


def reply(*pairs, sentence=""):
    return dict(message="테스트", continuation=sentence,
                edits=[dict(before=a, after=b) for a, b in pairs])


class AssistanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.editor = QPlainTextEdit("😀\n🌱 시료를 관찰했다.")
        self.editor.moveCursor(QTextCursor.End)
        self.panel = AssistantPanel(self.editor)
        self.panel.threads.store=ChatStore(":memory:")
        self.addCleanup(self.panel.threads.store.close)
        self.panel.reset(Path("main.tex"))
        self.panel.consent = True
        self.prompts = []
        self.panel.launch = self.prompts.append

    def tearDown(self):
        self.panel.dismiss()
        self.panel.close()
        self.editor.close()

    def test_translation_undo(self):
        self.panel.action("translate")
        self.assertNotIn("😀", self.prompts[0])
        self.panel.respond(reply(("시료를 관찰했다.", "We observed the sample.")))
        QTest.keyClick(self.editor, Qt.Key_Tab)
        self.assertEqual(self.editor.toPlainText(), "😀\n🌱 We observed the sample.")
        self.editor.undo()
        self.assertEqual(self.editor.toPlainText(), "😀\n🌱 시료를 관찰했다.")

    def test_next_insert(self):
        self.editor.setPlainText("😀 Hello.\nEnd.")
        self.editor.moveCursor(QTextCursor.EndOfBlock)
        self.panel.action("next")
        self.panel.respond(reply(sentence="Goodbye."))
        self.panel.apply()
        self.assertEqual(self.editor.toPlainText(), "😀 Hello. Goodbye.\nEnd.")

    def test_reject_unsafe_patches(self):
        for pairs in [[("abc", "x")], [("z", "x")], [("bcab", "x"), ("ca", "y")]]:
            with self.assertRaises(ValueError):
                patches("abcabc", reply(*pairs)["edits"])

    def test_stale_and_reset(self):
        self.panel.action("next")
        self.panel.respond(reply(sentence="Later."))
        self.editor.insertPlainText("New")
        self.assertIsNone(self.panel.pending)
        self.panel.reset(Path("other.tex"))
        self.assertFalse(self.panel.consent)
        with patch.object(self.panel, "allow", return_value=False):
            self.panel.action("next")
        self.assertEqual(len(self.prompts), 1)

    def test_review_chat_selection(self):
        self.editor.moveCursor(QTextCursor.StartOfBlock, QTextCursor.KeepAnchor)
        self.panel.compose.setPlainText("고쳐줘")
        self.panel.submit()
        self.assertNotIn("😀", self.prompts[0])
        self.panel.respond(reply(("🌱", "A"), ("관찰했다", "분석했다")))
        with patch("folio.assistant.assistant_panel.QDialog.exec", return_value=0):
            self.panel.apply()
        self.assertIn("관찰했다", self.editor.toPlainText())
        with patch("folio.assistant.assistant_panel.QDialog.exec", return_value=1):
            self.panel.apply()
        self.assertEqual(self.editor.toPlainText(), "😀\nA 시료를 분석했다.")
        self.editor.undo()
        self.assertEqual(self.editor.toPlainText(), "😀\n🌱 시료를 관찰했다.")

    def test_auto_debounce(self):
        with patch.object(self.panel, "allow", return_value=True):
            self.panel.auto_button.setChecked(True)
        self.panel.delay.setInterval(15)
        with patch.object(self.editor, "hasFocus", return_value=True):
            self.editor.insertPlainText(" English")
            self.editor.insertPlainText(" prose")
            QTest.qWait(70)
        self.assertEqual(len(self.prompts), 1)
        self.assertIn("English prose", self.prompts[0])
        self.panel.auto_button.setChecked(False)
        self.assertFalse(self.panel.kind)


if __name__ == "__main__":
    unittest.main()

class ReviewTests(unittest.TestCase):
    def test_ranges_and_translation(self):
        import sys
        from unittest.mock import Mock
        from folio.editor.design import Editor
        from folio.editor.edit_review import EditReview
        app = QApplication.instance() or QApplication([])
        e = Editor()
        settings = Mock()
        settings.value.return_value = ""
        r = e.review = EditReview(e, settings)
        e.setPlainText("😀 longer B")
        r.record([(3,"a","longer"),(5,"b","B")])
        a,b = r.changes()
        self.assertEqual(len(e.extraSelections()),3)
        e.textCursor().insertText("prefix ")
        self.assertEqual(a.left.position(),10)
        r.language.setCurrentIndex(1)
        settings.setValue.assert_called_with("reviewLanguage","한국어")
        script = "import json,sys; sys.stdin.buffer.read(); print(json.dumps(dict(message='ok')))"
        with patch("folio.editor.edit_review.command",return_value=(sys.executable,["-c",script])):
            r.translate((a,"한국어"))
            r.process.waitForFinished(5000)
        self.assertEqual(a.translations,{"한국어":"ok"})
        a.cursor().insertText("manual")
        self.assertEqual(r.changes(),[a,b])
        self.assertFalse(a.valid())
        e.setTextCursor(b.left)
        with patch("folio.editor.edit_review.QDialog.exec",return_value=3):
            r.inspect()
        self.assertTrue(e.toPlainText().endswith("manual b"))
        self.assertEqual(r.changes(),[a])

    def test_reopen_pending_reviews(self):
        from tempfile import TemporaryDirectory
        from PySide6.QtCore import QSettings
        from folio.editor.design import Editor
        from folio.editor.edit_review import EditReview
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp:
            def reopen(source, name="sample.tex"):
                e = Editor()
                e.setPlainText(source)
                settings = QSettings(str(Path(tmp)/"app.ini"), QSettings.IniFormat)
                r = e.review = EditReview(e,settings)
                r.restore(Path(tmp)/name)
                return r
            source = "😀 새\n줄!"
            r = reopen(source)
            r.record([(3,"old","새\n줄"),(7,"deleted","")])
            self.assertFalse(reopen(source,"other.tex").changes())
            conflict = reopen("external")
            self.assertEqual(len(conflict.changes()),2)
            self.assertFalse(conflict.marks())
            r = reopen(source)
            self.assertEqual(len(r.marks()),2)
            with patch("folio.editor.edit_review.QDialog.exec",side_effect=[2,0]):
                r.inspect()
            r = reopen(source)
            self.assertEqual([x.before for x in r.changes()],["deleted"])
            with patch("folio.editor.edit_review.QDialog.exec",return_value=3):
                r.inspect()
            self.assertEqual(r.editor.toPlainText(),source+"deleted")
            self.assertFalse(reopen(source+"deleted").changes())
