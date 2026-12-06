from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from folio.assistant.chat_store import ChatStore


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "논문"
        self.root.mkdir()
        self.db = Path(tmp.name) / "app" / "Folio" / "chat.sqlite3"
        self.image = dict(name="안내.png", data=b"test-image", thumb=b"test-thumb")

    def test_restore_project_and_images(self):
        edits = [dict(before="문장", after="Sentence.")]
        with patch.dict("os.environ", LOCALAPPDATA=str(self.db.parent.parent)):
            with closing(ChatStore()) as store:
                session = store.create(self.root)
                mid = store.append(session, "user", "표를\n읽어줘", "main.tex", [self.image])
                store.append(session, "assistant", "결과", "main.tex", edits=edits)
                second = store.create(self.root)
                store.rename(second, "초안")
                store.append(second, "user", "제목 유지")
                store.append(session, "system", "요청을 중지했습니다.")
                store.activate(session)
                store.create(self.root.parent / "other")
        self.assertFalse(list(self.root.iterdir()))
        with closing(ChatStore(self.db)) as restored:
            self.assertEqual(restored.sessions(self.root / "."), [(session, "표를 읽어줘"), (second, "초안")])
            user, assistant, system = restored.messages(session)
            self.assertEqual([user["role"], assistant["role"], system["role"]], ["user", "assistant", "system"])
            self.assertEqual(restored.attachments(mid), user["images"])
            self.assertEqual(restored.attachments(assistant["id"]), [])
            self.assertEqual((user["id"], user["file"], user["text"]), (mid, "main.tex", "표를\n읽어줘"))
            image, = user["images"]
            self.assertNotIn("data", image)
            self.assertEqual(restored.image(image["id"]), self.image)
            self.assertEqual(assistant["edits"], edits)
            restored.delete(session)
            self.assertEqual(restored.sessions(self.root), [(second, "초안")])
            with self.assertRaises(sqlite3.Error):
                restored.image(image["id"])

    def test_transaction_rollback(self):
        with closing(ChatStore(":memory:")) as store:
            session = store.create(self.root)
            with self.assertRaises(sqlite3.Error):
                store.append(session, "user", "broken", "", [self.image, dict(self.image, data=None)])
            self.assertEqual(store.messages(session), [])
            self.assertEqual(store.sessions(self.root), [(session, "새 대화")])
            self.assertEqual(store.db.execute("SELECT count(*) FROM images").fetchone(), (0,))

    def test_legacy_images_recall_and_restart(self):
        with closing(ChatStore(self.db)) as store:
            session = store.create(self.root)
            mid = store.append(session, "user", "그림", images=[self.image, self.image])
            first, second = [img["id"] for img in store.attachments(mid)]
            # Recreate the pre-recall schema in this temporary fixture.
            store.db.executescript("DROP TABLE recalled_images; DROP TABLE recall_settings;")
        with closing(ChatStore(self.db)) as store:
            self.assertEqual(store.recall_settings(session), (True, set()))
            self.assertEqual(store.messages(session)[0]["recalled"], [])
            store.append(session, "user", "비교해줘", recalled=[second, first])
            store.set_recall_settings(session, False, {second})
        with closing(ChatStore(self.db)) as store:
            self.assertEqual(store.recall_settings(session), (False, {second}))
            self.assertEqual(store.messages(session)[1]["recalled"], [second, first])
            self.assertEqual(store.messages(session)[1]["images"], [])
            self.assertEqual(store.db.execute("SELECT count(*) FROM images").fetchone(), (2,))
            store.delete(session)
            self.assertEqual(store.db.execute("SELECT count(*) FROM recalled_images").fetchone(), (0,))
            self.assertEqual(store.db.execute("SELECT count(*) FROM recall_settings").fetchone(), (0,))

    def test_recall_cannot_cross_sessions_or_bypass_exclusion(self):
        with closing(ChatStore(self.db)) as store:
            session = store.create(self.root)
            mid = store.append(session, "user", "그림", images=[self.image])
            image_id = store.attachments(mid)[0]["id"]
            other = store.create(self.root)
            with self.assertRaises(sqlite3.IntegrityError):
                store.append(other, "user", "금지", images=[self.image], recalled=[image_id])
            self.assertEqual(store.messages(other), [])
            self.assertEqual(store.sessions(self.root)[0], (other, "새 대화"))
            with self.assertRaises(sqlite3.IntegrityError):
                store.set_recall_settings(other, False, {image_id})
            self.assertEqual(store.recall_settings(other), (True, set()))
            with closing(ChatStore(self.db)) as window:
                for enabled, excluded in [(False, set()), (True, {image_id})]:
                    window.set_recall_settings(session, enabled, excluded)
                    with self.assertRaises(sqlite3.IntegrityError):
                        store.append(session, "user", "금지", recalled=[image_id])
            self.assertEqual(len(store.messages(session)), 1)

    def test_concurrent_appends_and_stale_id(self):
        with closing(ChatStore(self.db)) as store:
            session = store.create(self.root)

            def add(window):
                with closing(ChatStore(self.db)) as other:
                    for i in range(5):
                        other.append(session, "user", f"{window}-{i}")

            with ThreadPoolExecutor(max_workers=3) as pool:
                list(pool.map(add, range(3)))
            rows = store.messages(session)
            self.assertEqual(len({r["text"] for r in rows}), 15)
            self.assertEqual(store.sessions(self.root)[0][1], rows[0]["text"])
            with closing(ChatStore(self.db)) as other:
                other.delete(session)
                newer = other.create(self.root)
            with self.assertRaises(sqlite3.Error):
                store.append(session, "assistant", "stale response")
            self.assertEqual(store.messages(newer), [])
