"""Local conversation storage. The project path is a key, never a write target."""
import json
import os
from pathlib import Path
import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project TEXT NOT NULL,
    title TEXT,
    active INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS project_sessions ON sessions(project, active);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    file TEXT NOT NULL,
    edits TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS session_messages ON messages(session);
CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    thumb BLOB NOT NULL,
    data BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS message_images ON images(message);
CREATE TABLE IF NOT EXISTS paper_references (
    message INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    metadata TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recalled_images (
    message INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    image INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    PRIMARY KEY (message, image)
);
CREATE INDEX IF NOT EXISTS image_recalls ON recalled_images(image);
CREATE TABLE IF NOT EXISTS recall_settings (
    session INTEGER PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    enabled INTEGER NOT NULL,
    excluded TEXT NOT NULL
);
"""


def project_key(root):
    return os.path.normcase(str(Path(root).resolve()))


class ChatStore:
    """One connection per UI instance. Every change commits before returning."""
    def __init__(self, path=None):
        if path is None:
            local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
            path = Path(local) / "Folio" / "chat.sqlite3"
        self.path = ":memory:" if path == ":memory:" else Path(path).resolve()
        if self.path != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=5, isolation_level="IMMEDIATE")
        try:
            self.db.execute("PRAGMA foreign_keys = ON")
            self.db.execute("PRAGMA secure_delete = ON")
            self.db.executescript(SCHEMA)
        except sqlite3.Error:
            self.close()
            raise

    def close(self):
        self.db.close()

    def sessions(self, root):
        return self.db.execute(
            "SELECT id, COALESCE(title, '새 대화') FROM sessions WHERE project=? "
            "ORDER BY active DESC, id DESC", (project_key(root),)
        ).fetchall()

    def create(self, root):
        project = project_key(root)
        with self.db:
            return self.db.execute(
                "INSERT INTO sessions(project,active) "
                "SELECT ?, COALESCE(MAX(active),0)+1 FROM sessions WHERE project=?",
                (project, project)
            ).lastrowid

    @staticmethod
    def _require(exists):
        if not exists:
            raise sqlite3.IntegrityError("대화가 더 이상 존재하지 않습니다. 대화 목록을 다시 여세요.")

    def _touch(self, session, default_title=None):
        # Sequence is allocated inside the write transaction, even across windows.
        self._require(self.db.execute(
            "UPDATE sessions SET title=COALESCE(title,?), "
            "active=(SELECT MAX(s.active)+1 FROM sessions AS s WHERE s.project=sessions.project) "
            "WHERE id=?", (default_title, session)
        ).rowcount)

    def activate(self, session):
        with self.db:
            self._touch(session)

    def rename(self, session, title):
        title = title.strip()
        if not title:
            raise ValueError("대화 이름을 입력하세요.")
        with self.db:
            self._require(self.db.execute(
                "UPDATE sessions SET title=? WHERE id=?", (title, session)
            ).rowcount)

    def delete(self, session):
        with self.db:
            self._require(self.db.execute("DELETE FROM sessions WHERE id=?", (session,)).rowcount)

    def _require_images(self, session, image_ids):
        for iid in image_ids:
            if type(iid) is not int or not self.db.execute(
                "SELECT 1 FROM images JOIN messages ON messages.id=images.message "
                "WHERE images.id=? AND messages.session=? AND messages.role='user'",
                (iid, session)
            ).fetchone():
                raise sqlite3.IntegrityError("이 대화에 첨부한 이미지를 찾을 수 없습니다.")

    def recall_settings(self, session):
        row = self.db.execute(
            "SELECT enabled,excluded FROM sessions LEFT JOIN recall_settings ON session=sessions.id "
            "WHERE sessions.id=?", (session,)
        ).fetchone()
        self._require(row)
        if row[0] is None:
            return True, set()
        return bool(row[0]), set(json.loads(row[1]))

    def set_recall_settings(self, session, enabled, excluded):
        excluded = set(excluded)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._require_images(session, excluded)
            self.db.execute(
                "INSERT OR REPLACE INTO recall_settings(session,enabled,excluded) VALUES (?,?,?)",
                (session, bool(enabled), json.dumps(sorted(excluded)))
            )

    def append(self, session, role, text, file="", images=(), edits=(), recalled=(), paper=None):
        title = None
        if role == "user":
            title = " ".join(text.split())[:60] or (images[0]["name"] if images else None)
        with self.db:
            self._touch(session, title)
            # Check under the write lock, before inserting any new attachments.
            recalled = list(recalled)
            if recalled:
                self._require_images(session, recalled)
                enabled, excluded = self.recall_settings(session)
                if not enabled or excluded.intersection(recalled):
                    raise sqlite3.IntegrityError("그림 참조 설정이 바뀌었습니다. 대화 기록을 다시 읽으세요.")
            mid = self.db.execute(
                "INSERT INTO messages(session,role,text,file,edits) VALUES (?,?,?,?,?)",
                (session, role, text, str(file), json.dumps(edits, ensure_ascii=False))
            ).lastrowid
            self.db.executemany(
                "INSERT INTO images(message,name,thumb,data) VALUES (?,?,?,?)",
                ((mid, img["name"], img["thumb"], img["data"]) for img in images)
            )
            self.db.executemany(
                "INSERT INTO recalled_images(message,image,position) VALUES (?,?,?)",
                ((mid, iid, pos) for pos, iid in enumerate(recalled))
            )
            if paper:
                self.db.execute("INSERT INTO paper_references(message,metadata) VALUES (?,?)",
                                (mid,json.dumps(paper,ensure_ascii=False)))
            return mid

    def messages(self, session):
        # Keep reads on the same snapshot. Full images load only on demand.
        with self.db:
            self.db.execute("BEGIN")
            self._require(self.db.execute("SELECT 1 FROM sessions WHERE id=?", (session,)).fetchone())
            messages = {
                mid: dict(id=mid, role=role, text=text, file=file, images=[], recalled=[], edits=json.loads(edits))
                for mid, role, text, file, edits in self.db.execute(
                    "SELECT id,role,text,file,edits FROM messages WHERE session=? ORDER BY id",
                    (session,)
                )
            }
            for mid, iid, name, thumb in self.db.execute(
                "SELECT message,images.id,name,thumb FROM messages JOIN images ON messages.id=message "
                "WHERE session=? ORDER BY images.id", (session,)
            ):
                messages[mid]["images"].append(dict(id=iid, name=name, thumb=thumb))
            for mid, iid in self.db.execute(
                "SELECT message,image FROM recalled_images JOIN messages ON messages.id=message "
                "WHERE session=? ORDER BY message,position", (session,)
            ):
                messages[mid]["recalled"].append(iid)
            for mid,metadata in self.db.execute(
                "SELECT message, metadata FROM paper_references JOIN messages ON messages.id=message "
                "WHERE session=?", (session,)
            ):
                messages[mid]["paper"]=json.loads(metadata)
        return list(messages.values())

    def attachments(self, message_id):
        return [dict(id=iid, name=name, thumb=thumb) for iid, name, thumb in self.db.execute(
            "SELECT id,name,thumb FROM images WHERE message=? ORDER BY id", (message_id,)
        )]

    def image(self, image_id):
        row = self.db.execute("SELECT name,data,thumb FROM images WHERE id=?", (image_id,)).fetchone()
        if not row:
            raise sqlite3.IntegrityError("첨부 이미지를 찾을 수 없습니다.")
        return dict(name=row[0], data=row[1], thumb=row[2])
