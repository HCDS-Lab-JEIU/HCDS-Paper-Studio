"""Publish an explicitly reviewed snapshot to the current branch's upstream."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from PySide6.QtCore import QThread, Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QProgressBar,
)


class PublishError(RuntimeError):
    pass


def git(root, *args, index=None, data=None):
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never",
               GIT_NO_REPLACE_OBJECTS="1")
    if index:
        env["GIT_INDEX_FILE"] = str(index)
    try:
        result = subprocess.run(
            ["git", "--literal-pathspecs", "-c", "core.quotepath=false", *args],
            cwd=root, env=env, input=data or b"", capture_output=True,
            timeout=150, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError:
        raise PublishError("Git 설치와 프로젝트 폴더를 확인하세요.") from None
    except subprocess.TimeoutExpired:
        raise PublishError(f"git {args[0]} 시간 초과. 네트워크와 Git 인증을 확인하세요.") from None
    if result.returncode:
        # Git diagnostics can contain the complete credential-bearing remote URL.
        raise PublishError(f"git {args[0]} 실패. 저장소 상태와 Git 인증을 확인하세요.")
    return result.stdout


def line(root, *args, **kwargs):
    rows = git(root, *args, **kwargs).decode().splitlines()
    if len(rows) != 1 or not rows[0]:
        raise PublishError("단일 게시 대상을 확인할 수 없습니다.")
    return rows[0]


@dataclass(frozen=True)
class Target:
    branch: str
    remote: str
    ref: str
    url: str
    base: str


def target(root):
    if not (root / ".git").is_dir() or Path(line(root, "rev-parse", "--show-toplevel")).resolve() != root.resolve():
        raise PublishError("기존 Git 또는 Overleaf 프로젝트를 clone한 뒤 저장소의 최상위 폴더를 여세요.")
    if any((root / ".git" / name).exists() for name in (
        "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply",
        "rebase-merge", "sequencer", "BISECT_START", "index.lock",
    )):
        raise PublishError("진행 중인 Git 작업을 먼저 마치세요.")
    try:
        branch = line(root, "symbolic-ref", "HEAD")
        name = branch.removeprefix("refs/heads/")
        remote = line(root, "config", "--get-all", f"branch.{name}.remote")
        ref = line(root, "config", "--get-all", f"branch.{name}.merge")
        if not ref.startswith("refs/heads/") or remote.startswith((".", "-")):
            raise PublishError()
        git(root, "check-ref-format", ref)
        url = line(root, "remote", "get-url", "--all", remote)
        push = line(root, "remote", "get-url", "--push", "--all", remote)
    except PublishError:
        raise PublishError("현재 브랜치에 원격 추적 브랜치(upstream) 하나를 설정하세요.") from None
    if push != url:
        raise PublishError("가져오기와 게시 주소가 다릅니다. Git 원격 설정을 확인하세요.")
    if line(root, "config", "--bool", "--default", "false", "--get", f"remote.{remote}.mirror") != "false":
        raise PublishError("미러 원격에는 게시할 수 없습니다.")
    if "://" in url:
        parsed = urlsplit(url)
        if (parsed.scheme not in ("https", "ssh", "file") or parsed.password
                or parsed.query or parsed.fragment
                or (parsed.scheme == "https" and parsed.username not in (None, "git"))):
            raise PublishError("토큰 없는 HTTPS 또는 SSH 주소와 Git 자격 증명 관리자를 사용하세요.")
    elif not (Path(url).is_absolute() or re.fullmatch(r"[\w.-]+@[\w.-]+:[^\s]+", url)):
        raise PublishError("지원하지 않는 Git 원격 주소입니다.")
    return Target(branch, remote, ref, url, line(root, "rev-parse", "HEAD"))


def allowed(name, root):
    p = Path(name)
    if p.is_absolute() or p.drive or any(
        part.startswith(".") or part.lower() in {
            "build", "out", "output", "cache", "temp", "tmp", "notes",
            "backup", "secrets", "credentials", "node_modules", "__pycache__",
        } for part in p.parts
    ):
        return False
    full = root / p
    if full.resolve() != full.absolute() or full.is_dir():
        return False
    if re.search(r"(^|[-_.\s])(notes?|memo|secrets?|credentials?|passwords?|tokens?|api[-_]?keys?|메모)([-_.\s]|$)",
                 p.stem, re.I):
        return False
    if p.suffix.lower() == ".pdf":
        # Published figures may be PDFs. Never offer the manuscript build.
        return (not full.with_suffix(".tex").exists() and any(
            part.lower() in {"img", "image", "images", "fig", "figs", "figure", "figures", "graphics"}
            for part in p.parts[:-1]
        ))
    return p.suffix.lower() in {
        ".tex", ".bib", ".cls", ".sty", ".bst", ".bbx", ".cbx", ".clo",
        ".def", ".tikz", ".png", ".jpg", ".jpeg", ".eps", ".svg", ".csv",
    }


def changes(root):
    rows = git(root, "status", "--porcelain=v1", "--no-renames",
               "--untracked-files=all", "-z").decode().split("\0")
    result = {}
    for row in filter(None, rows):
        if row[:2] not in ("??", " M", " D"):
            raise PublishError("스테이징된 변경, 파일 유형 변경 또는 충돌이 있습니다. Git에서 먼저 정리하세요.")
        result[row[3:]] = {"??": "추가", " M": "수정", " D": "삭제"}[row[:2]]
    return result


def _export(root, tree, folder):
    """Use raw blobs, including export-ignored files, without checkout filters."""
    records = git(root, "ls-tree", "-r", "-z", tree).split(b"\0")
    for record in filter(None, records):
        meta, raw = record.split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        name = raw.decode()
        path = folder / name
        if (mode not in ("100644", "100755") or kind != "blob"
                or not path.resolve().is_relative_to(folder.resolve())
                or any(c in name for c in "\\:") or ".git" in name.lower().split("/")):
            raise PublishError("링크, 서브모듈 또는 지원하지 않는 경로가 있어 컴파일을 중단했습니다.")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as file:
            file.write(git(root, "cat-file", "blob", oid))


@dataclass(frozen=True)
class Candidate:
    target: Target
    commit: str
    paths: tuple
    diff: str


def prepare(root, main, expected, selected, message, compiler=None):
    if not selected or not message.strip():
        raise PublishError("게시할 파일과 커밋 메시지를 지정하세요.")
    rel = main.resolve().relative_to(root.resolve())
    if target(root) != expected:
        raise PublishError("게시 대상이 변경되었습니다. 다시 열어 확인하세요.")
    dirty = changes(root)
    if any(name not in dirty or not allowed(name, root) for name in selected):
        raise PublishError("선택한 변경을 확인할 수 없습니다. 파일 목록을 다시 확인하세요.")
    git(root, "fetch", "--no-tags", "--no-recurse-submodules", "--refmap=",
        expected.remote, expected.ref)
    tip = line(root, "rev-parse", "FETCH_HEAD")
    if tip != expected.base:
        try:
            git(root, "merge-base", "--is-ancestor", expected.base, tip)
        except PublishError:
            raise PublishError("미게시 로컬 커밋이 있거나 브랜치가 갈라졌습니다. Git에서 이력을 검토하고 동기화하세요.") from None
        if target(root) != expected:
            raise PublishError("Git 상태가 변경되었습니다. 다시 시도하세요.")
        changes(root)
        try:
            git(root, "merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", tip)
        except PublishError:
            raise PublishError("원격 변경을 안전하게 통합할 수 없습니다. 겹친 파일을 Git에서 확인하세요.") from None
    current = target(root)
    if current != Target(expected.branch, expected.remote, expected.ref, expected.url, tip):
        raise PublishError("검사 중 원격 또는 브랜치가 변경되었습니다.")
    dirty = changes(root)
    if any(name not in dirty or not allowed(name, root) for name in selected):
        raise PublishError("동기화 후 선택한 변경이 달라졌습니다. 다시 확인하세요.")
    with TemporaryDirectory(prefix="folio-publish-") as tmp:
        index = Path(tmp) / "index"
        git(root, "read-tree", tip, index=index)
        git(root, "add", "-A", "--", *selected, index=index)
        tree = line(root, "write-tree", index=index)
        names = git(root, "diff", "--name-only", "--no-renames", "-z", tip, tree).decode()
        if set(filter(None, names.split("\0"))) != set(selected):
            raise PublishError("실제 변경과 선택 목록이 다릅니다. 게시를 중단했습니다.")
        folder = Path(tmp) / "project"
        folder.mkdir()
        _export(root, tree, folder)
        if not (folder / rel).is_file():
            raise PublishError("게시할 프로젝트에 메인 TeX 파일이 없습니다.")
        if compiler is None:
            from folio.preview.preview import compile_pdf
            compiler = compile_pdf
        if not compiler(folder, folder / rel, {}).startswith(b"%PDF-"):
            raise PublishError("PDF 생성에 실패했습니다.")
    try:
        commit = line(root, "commit-tree", tree, "-p", tip, data=message.strip().encode())
    except PublishError:
        raise PublishError("커밋 생성 실패. Git user.name과 user.email을 확인하세요.") from None
    diff = git(root, "diff", "--no-color", "--no-ext-diff", "--no-textconv",
               "--no-renames", "--stat", "--patch", tip, commit).decode(errors="replace")
    return Candidate(current, commit, tuple(selected), diff)


def _remote_tip(root, t):
    return line(root, "ls-remote", "--refs", "--exit-code", t.remote, t.ref).split()[0]


def send(root, candidate):
    t, oid = candidate.target, candidate.commit
    if target(root) != t or _remote_tip(root, t) != t.base:
        raise PublishError("검토 후 원격 또는 브랜치가 바뀌었습니다. 다시 검사하세요.")
    changes(root)
    try:
        git(root, "push", "--no-follow-tags", "--recurse-submodules=no",
            t.remote, f"{oid}:{t.ref}")
    except PublishError:
        # A broken connection can hide an otherwise successful upload.
        pass
    try:
        verified = _remote_tip(root, t) == oid
    except PublishError:
        verified = False
    if not verified:
        raise PublishError(f"원격에서 {oid[:12]}을 확인하지 못했습니다. 재시도 전 원격 이력과 쓰기 권한을 확인하세요.")
    try:
        if target(root) != t:
            raise PublishError()
        changes(root)
        # Stage the exact reviewed blobs. Later disk edits remain unstaged.
        git(root, "restore", "--staged", f"--source={oid}", "--", *candidate.paths)
        git(root, "update-ref", "-m", "HCDS Paper Studio publish", t.branch, oid, t.base)
    except Exception:
        raise PublishError(f"원격 게시 {oid[:12]}은 확인됐지만 로컬 동기화가 끝나지 않았습니다. Git 상태를 확인하세요.") from None
    return oid


class _Job(QThread):
    def __init__(self, parent, work):
        super().__init__(parent)
        self.work, self.error = work, None

    def run(self):
        try:
            self.result = self.work()
        except Exception as exc:
            self.error = str(exc) or "Git 프로젝트를 확인하세요."


class PublishDialog(QDialog):
    def __init__(self, parent, root, main):
        super().__init__(parent)
        self.root, self.main = root, main
        self.job = self.candidate = None
        self.resize(670, 565)
        self.setWindowTitle("Git · Overleaf 게시")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 22)
        outer.setSpacing(12)
        self.heading = QLabel("게시 대상 확인")
        self.heading.setStyleSheet("font-size:19px;font-weight:600")
        self.address = QLabel()
        self.address.setWordWrap(True)
        self.address.setTextFormat(Qt.PlainText)
        self.address.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.files = QListWidget()
        self.review = QPlainTextEdit()
        self.review.setReadOnly(True)
        self.review.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.review.hide()
        self.message = QLineEdit("Update manuscript")
        self.message.setPlaceholderText("커밋 메시지")
        self.message.setAccessibleName("커밋 메시지")
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setFixedHeight(4)
        for w in (self.heading, self.address, self.files, self.review,
                  self.message, self.notice, self.bar):
            outer.addWidget(w)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.cancel = QPushButton("닫기")
        self.action = QPushButton("동기화 및 PDF 검사")
        self.action.setAutoDefault(False)
        self.cancel.setAutoDefault(False)
        self.action.setStyleSheet("QPushButton:enabled { background:#126b5d;color:white;border-radius:8px;padding:8px 14px; }")
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.action)
        outer.addLayout(buttons)
        self.cancel.clicked.connect(self.reject)
        self.action.clicked.connect(self.advance)
        self._start(lambda: (target(root), changes(root)), self._show_files,
                    "저장소와 변경 목록을 읽고 있습니다.")

    def reject(self):
        if self.job is None:
            super().reject()

    def _busy(self, busy):
        self.bar.setVisible(busy)
        for w in (self.files, self.message, self.action, self.cancel):
            w.setEnabled(not busy)

    def _start(self, work, done, notice):
        self.notice.setText(notice)
        self._busy(True)
        self.done_callback = done
        self.job = _Job(self, work)
        self.job.finished.connect(self._finish)
        self.job.start()

    def _finish(self):
        job, self.job = self.job, None
        self._busy(False)
        if job.error is not None:
            self.heading.setText("게시 상태 확인")
            self.files.hide()
            self.message.hide()
            self.review.show()
            self.review.setPlainText(job.error)
            self.action.hide()
            self.notice.setText("문제를 해결한 뒤 게시 창을 다시 여세요.")
        else:
            self.done_callback(job.result)
        job.deleteLater()

    def _show_files(self, result):
        t, dirty = result
        self.dest = t
        self.heading.setText("1 / 2    게시할 파일 선택")
        self.address.setText(f"{t.url}\n{t.branch[11:]}  →  {t.remote}/{t.ref[11:]}    ·    {self.main.relative_to(self.root)}")
        for name, label in dirty.items():
            if allowed(name, self.root):
                item = QListWidgetItem(f"{label}    {name}", self.files)
                item.setData(Qt.UserRole, name)
                item.setCheckState(Qt.Unchecked)
        skipped = len(dirty) - self.files.count()
        self.notice.setText(f"논문에 필요한 파일만 선택하세요. 제외된 변경 {skipped}개.\n"
                            "검사하면 최신 원격 변경을 로컬에 통합합니다. 취소해도 통합한 변경은 남습니다.")
        if not self.files.count():
            self.action.setEnabled(False)
            self.notice.setText(f"게시할 수 있는 파일 변경이 없습니다. 제외된 변경 {skipped}개.")

    def advance(self):
        if self.candidate:
            self._start(lambda: send(self.root, self.candidate), self._verified,
                        "선택한 변경을 게시하고 원격 커밋을 확인하고 있습니다.")
            return
        items = (self.files.item(i) for i in range(self.files.count()))
        selected = [item.data(Qt.UserRole) for item in items if item.checkState() == Qt.Checked]
        message = self.message.text().strip()
        if not selected or not message:
            QMessageBox.information(self, "게시", "게시할 파일과 커밋 메시지를 지정하세요.")
            return
        self._start(lambda: prepare(self.root, self.main, self.dest, selected, message),
                    self._review, "원격 변경을 확인하고 게시할 버전으로 PDF를 만들고 있습니다.")

    def _review(self, candidate):
        self.candidate = candidate
        self.heading.setText("2 / 2    PDF 검사 완료 · 변경 검토")
        self.files.hide()
        self.review.setPlainText(candidate.diff)
        self.review.show()
        self.message.setReadOnly(True)
        self.notice.setText("인증 정보와 작업 메모가 없는지 확인하세요. 이 버전만 게시하며 검사 이후의 편집은 제외됩니다.")
        self.action.setText(f"{len(candidate.paths)}개 파일 게시")
        self.review.setFocus()

    def _verified(self, oid):
        QMessageBox.information(self, "게시 완료", f"원격 브랜치에서 커밋 {oid[:12]}을 확인했습니다.")
        self.accept()


def publish(parent, root: Path, main: Path):
    if not main or not main.resolve().is_relative_to(root.resolve()):
        QMessageBox.warning(parent, "게시", "프로젝트 안의 메인 TeX 파일을 선택하세요.")
        return False
    return PublishDialog(parent, root.resolve(), main.resolve()).exec() == QDialog.Accepted
