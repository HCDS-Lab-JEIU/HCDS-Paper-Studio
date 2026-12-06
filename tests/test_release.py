"""Check documentation, the bundled guide, and the default-deny distribution policy."""
from folio import ROOT
from pathlib import Path
import os
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote

from folio.assistant import assistant_panel



class DistributionTests(unittest.TestCase):
    def test_frozen_engine_never_uses_path(self):
        from folio.preview import preview
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root/"tools"/"tectonic.exe"
            exe.parent.mkdir()
            with patch.object(preview, "FROZEN", True), patch.object(preview, "ROOT", root), \
                    patch.object(preview.shutil, "which", side_effect=AssertionError):
                with self.assertRaises(RuntimeError):
                    preview.tectonic_path()
                exe.touch()
                self.assertEqual(Path(preview.tectonic_path()), exe)

    def test_docs(self):
        for name in ("README.md","docs/user-guide/README.md","AGENTS.md","agent.md"):
            doc=ROOT/name
            for target in re.findall(r"\]\(([^)]+)\)",doc.read_text("utf-8")):
                if target.startswith(("https:","#")):
                    continue
                local=(doc.parent/unquote(target.split("#")[0])).resolve()
                valid=local.is_dir() if target.endswith("/") else local.is_file()
                self.assertTrue(local.is_relative_to(ROOT) and valid,target)

    def test_guide(self):
        self.assertIn("Figure 1",assistant_panel.chat_guide())
        self.assertNotIn("440 Hz",assistant_panel.chat_guide())
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            (path/"agent.md").write_text("private notes",encoding="utf-8")
            with patch.object(assistant_panel,"ROOT",path):
                self.assertEqual(assistant_panel.chat_guide(),"")

    def test_private_files_ignored(self):
        names=["chat.sqlite3","chat.sqlite3-wal","history.json","agent.local.md",
               "sessions/thread.jsonl",".env","tools.txt","python.local.txt",
               "credentials.txt","HCDS-Paper-Studio.exe","docs/images/personal.png",
               "draft/main.tex","The Geometry of Sound/draft.tex"]
        with tempfile.TemporaryDirectory() as tmp:
            env={k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_CONFIG_GLOBAL=str(Path(tmp)/"unset"),GIT_CONFIG_NOSYSTEM="1")
            subprocess.run(["git","init","-q",tmp],check=True,env=env)
            (Path(tmp)/".gitignore").write_bytes((ROOT/".gitignore").read_bytes())
            output=subprocess.check_output(["git","-C",tmp,"check-ignore","--",*names],
                                           text=True,env=env)
            self.assertEqual(set(output.splitlines()),set(names))

    @unittest.skipUnless(os.getenv("FOLIO_TEST_TECTONIC"),"needs Tectonic")
    def test_sample(self):
        import threading
        from folio.preview.preview import Workspace
        from folio.paper.paper_context import build
        folder=ROOT/"The Geometry of Sound"
        main=folder/"main.tex"
        workspace=Workspace()
        self.addCleanup(workspace.close)
        workspace.compile(folder,main,{},threading.Event())
        fig=build(folder,main,{},workspace.labels)["figures"][0]
        self.assertEqual(fig["number"],"1")
        self.assertTrue(fig["verified"])
        self.assertTrue(fig["mentions"])
