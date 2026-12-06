"""Synthetic tests of paper-aware chat; no user files or prompts are used."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase,skipUnless
from unittest.mock import patch
import time

from PySide6.QtWidgets import QApplication,QPlainTextEdit
from folio.assistant.assistant_panel import AssistantPanel
from folio.assistant.chat_store import ChatStore
from tests.test_conversation import picture


class PaperChatTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        main=root/"main.tex"
        method=root/"method.tex"
        main.write_text(r"\documentclass{article}\begin{document}\input{method}\input{results}\end{document}")
        method.write_text("Outdated")
        (root/"unrelated.tex").write_text("UNRELATED")
        (root/"diagram.png").write_bytes(picture()["data"])
        (root/"results.tex").write_text(r"The specimen is named ORION. See Fig.~\ref{fig:test}.")
        fresh=r"\begin{figure}\includegraphics{diagram.png}\caption{Specimen}\label{fig:test}\end{figure}"
        self.p=AssistantPanel(QPlainTextEdit(main.read_text()))
        self.p.threads.store=ChatStore(":memory:")
        self.addCleanup(self.p.threads.store.close)
        self.addCleanup(self.p.stop_chat)
        self.p.reset(main,root)
        self.p.paper.bind(SimpleNamespace(_source=(root,main,{method:fresh}),labels={"fig:test":("3","2")},
                                          _pdf=b"ready",doc=None))
        self.p.compose.setPlainText("Figure 3을 설명해 줘.")

    def test_whole_scope_and_restore(self):
        p=self.p
        p.threads.record("user","past","main.tex",[picture()]*3)
        with patch.object(p.paper,"confirm",return_value=True),patch.object(p,"launch") as send:
            p.submit()
            prompt=send.call_args.args[0]
            payload=json.loads(prompt.splitlines()[-1])
            self.assertNotIn("UNRELATED",prompt)
            self.assertNotIn("Outdated",prompt)
            self.assertNotIn("ORION",payload["source"])
            fig=payload["paper"]["figures"][0]
            self.assertTrue(fig["verified"])
            self.assertEqual(fig["mentions"][0]["file"],"results.tex")
            self.assertIn("ORION",fig["mentions"][0]["text"])
            self.assertEqual([im["paper_figure"] for im in payload["images"]],["3"])
            self.assertEqual(len(p.outgoing),1)
        p.threads.reload()
        p.compose.setPlainText("그 그림의 캡션을 줄여줘")
        self.assertEqual(p.paper.targets()[0]["labels"],["fig:test"])
        p.compose.setPlainText("Fig. 3과 #1 비교")
        self.assertEqual([i["number"] for i in p.recall.selected],[1])

    def test_denial_or_narrow_scope(self):
        p=self.p
        with patch.object(p.paper,"confirm",return_value=False),patch.object(p,"launch") as send:
            p.submit()
            send.assert_not_called()
            self.assertFalse(p.threads.rows)
        p.paper.whole.setChecked(False)
        p.consent=True
        with patch.object(p,"launch") as send:
            p.submit()
            self.assertNotIn("ORION",send.call_args.args[0])
            self.assertFalse(p.outgoing)

    @skipUnless(os.getenv("FOLIO_TEST_VISION"),"Optional synthetic paper and Codex")
    def test_live(self):
        p=self.p
        p.compose.setPlainText("For Figure 3, give the specimen name from the text, its color and shape. In English.")
        with patch.object(p.paper,"confirm",return_value=True):
            p.submit()
        end=time.monotonic()+125
        while p.process and time.monotonic()<end:
            self.app.processEvents()
            time.sleep(.02)
        answer=p.threads.rows[-1]["text"].lower()
        self.assertIn("orion",answer)
        self.assertRegex(answer,"red|빨간|붉은")
        self.assertRegex(answer,"circ|원")
