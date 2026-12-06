"""Network-free checks against disposable local remotes."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from folio.paper.publish import PublishError, allowed, changes, git, line, prepare, send, target


class PublishTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        parent = Path(temp.name).resolve()
        env = patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": str(parent / "unset"), "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Tester", "GIT_COMMITTER_NAME": "Tester",
            "GIT_AUTHOR_EMAIL": "test@example.org", "GIT_COMMITTER_EMAIL": "test@example.org",
        })
        env.start()
        self.addCleanup(env.stop)
        self.remote = parent / "remote.git"
        self.root = parent / "논문 A"
        self.other = parent / "other"
        self.root.mkdir()
        git(parent, "init", "--bare", "-b", "master", str(self.remote))
        git(self.root, "init", "-b", "main")
        git(self.root, "remote", "add", "origin", str(self.remote))
        self.main = self.root / "main.tex"
        self.main.write_text("original")
        (self.root / "old.tex").write_text("old")
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "initial")
        git(self.root, "push", "-u", "origin", "main:master")
        git(parent, "clone", str(self.remote), str(self.other))
        self.before = target(self.root)
        self.main.write_text("local")

    def upstream(self, path):
        (self.other / path).write_text("remote")
        git(self.other, "add", ".")
        git(self.other, "commit", "-m", "upstream")
        git(self.other, "push")

    def check(self, compiler=lambda *_: b"%PDF-test", paths=("main.tex",)):
        return prepare(self.root, self.main, self.before, paths, "논문 수정", compiler)

    def test_reviewed_snapshot(self):
        self.upstream("new.bib")
        (self.root / "draft.tex").write_text("private")
        (self.root / "old.tex").unlink()
        (self.root / "장 1.tex").write_text("section")

        def compile_check(folder, main, overlays):
            self.assertEqual(main.read_text(), "local")
            self.assertEqual((folder / "new.bib").read_text(), "remote")
            self.assertFalse((folder / "draft.tex").exists())
            self.assertFalse((folder / "old.tex").exists())
            return b"%PDF-test"
        candidate = self.check(compile_check, ("old.tex", "장 1.tex", "main.tex"))
        self.main.write_text("later")
        oid = send(self.root, candidate)
        self.assertEqual(oid, line(self.remote, "rev-parse", "HEAD"))
        self.assertEqual(oid, line(self.root, "rev-parse", "HEAD"))
        self.assertEqual(line(self.remote, "show", "HEAD:main.tex"), "local")
        self.assertEqual(self.main.read_text(), "later")
        self.assertEqual(changes(self.root), {"main.tex": "수정", "draft.tex": "추가"})

    def test_overlap(self):
        self.upstream("main.tex")
        with self.assertRaises(PublishError):
            self.check()
        self.assertEqual(self.main.read_text(), "local")
        self.assertEqual(line(self.remote, "show", "HEAD:main.tex"), "remote")

    def test_compilation_failure(self):
        with self.assertRaises(PublishError):
            self.check(lambda *_: b"")
        self.assertEqual(line(self.remote, "rev-parse", "HEAD"), self.before.base)
        self.assertEqual(changes(self.root), {"main.tex": "수정"})

    def test_remote_race(self):
        candidate = self.check()
        self.upstream("new.bib")
        with self.assertRaises(PublishError):
            send(self.root, candidate)
        self.assertEqual(line(self.remote, "show", "HEAD:main.tex"), "original")

    def test_staging_and_filter(self):
        for name in (".env", "build/log.tex", "notes.tex", "api_key.csv", "main.pdf", "../bad.tex"):
            self.assertFalse(allowed(name, self.root))
        self.assertTrue(allowed("Image/plot.pdf", self.root))
        git(self.root, "add", "main.tex")
        with self.assertRaises(PublishError):
            self.check()
        self.assertEqual(line(self.root, "diff", "--cached", "--name-only"), "main.tex")


if __name__ == "__main__":
    unittest.main()
