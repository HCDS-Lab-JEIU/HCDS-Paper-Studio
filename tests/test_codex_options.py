"""Exercise the shared Codex options without launching Codex."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from folio.assistant.assistant_panel import AssistantPanel, command, request_timeout
from folio.assistant.chat_store import ChatStore
from folio.editor.edit_review import EditReview


class CodexOptions(unittest.TestCase):
    @patch("folio.assistant.assistant_panel.codex_path", return_value="codex")
    def test_overrides_and_defaults(self, _):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            args = command(path)[1]
            self.assertNotIn("--model", args)
            self.assertIn('model_reasoning_effort="low"', args)
            self.assertFalse(any("reasoning_effort" in a for a in command(path, "", "")[1]))
            args = command(path, "example-model", "ultra")[1]
            self.assertEqual(args[args.index("--model")+1], "example-model")
            self.assertIn('model_reasoning_effort="ultra"', args)
            self.assertIn("--ignore-user-config", args)
            self.assertGreater(request_timeout("ultra"), request_timeout("low"))
            for pair in (("--config", "low"), ("", 'low"\nsomething=true')):
                with self.assertRaises(ValueError):
                    command(path, *pair)

    def test_edit_and_hover_use_same_options(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder)/"settings.ini"), QSettings.IniFormat)
            editor = QPlainTextEdit("The waves is visible.")
            editor.moveCursor(QTextCursor.End)
            panel = AssistantPanel(editor, settings)
            panel.threads.store = ChatStore(":memory:")
            panel.reset(Path(folder)/"main.tex")
            panel.consent = True
            review = EditReview(editor, settings, panel.models)
            options = ("example-model", "high")
            panel.models.set_values(*options)
            try:
                with patch("folio.assistant.assistant_panel.command", side_effect=ValueError) as run:
                    for kind in ("grammar", "translate", "next"):
                        run.reset_mock()
                        panel.action(kind)
                        self.assertEqual(run.call_args.args[1:], options)
                with patch("folio.editor.edit_review.command", side_effect=ValueError) as run:
                    review.translate((SimpleNamespace(after="Two waves."), "한국어"))
                    self.assertEqual(run.call_args.args[1:], options)
            finally:
                panel.threads.store.close()
                review.close()
                panel.close()
                editor.close()
