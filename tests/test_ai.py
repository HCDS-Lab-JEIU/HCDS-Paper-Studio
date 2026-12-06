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
