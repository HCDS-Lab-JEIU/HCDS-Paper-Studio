"""Project-scoped chat navigation, transcript and local attachment viewer."""
import html
import sqlite3
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QImage, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QInputDialog, QLabel, QMenu,
                               QMessageBox, QPushButton, QSizePolicy, QTextBrowser, QVBoxLayout,
                               QWidget)
from folio.assistant.chat_store import ChatStore
from folio.assistant.chat_images import view_image
from folio.assistant.image_context import all_images
from folio.editor.design import icon, Combo

ERRORS = (sqlite3.Error, OSError, ValueError, KeyError)


def safe(text):
    return html.escape(text).replace("\n", "<br>")


class Conversation(QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.store = self.session = self.root = None
        self.rows = []
        self.numbers = {}
        self.drafts = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        controls = QHBoxLayout()
        controls.setSpacing(4)
        layout.addLayout(controls)
        self.selector = Combo()
        self.selector.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.selector.setAccessibleName("대화 기록")
        self.history_icon = icon("history", "#64748b")
        self.selector.setToolTip("이 논문의 이전 대화 열기")
        self.selector.activated.connect(self.switch)
        controls.addWidget(self.selector,1)
        new = QPushButton(icon("plus", "#2563eb"), "새 대화")
        new.setObjectName("flat")
        new.clicked.connect(self.new)
        controls.addWidget(new)
        more = QPushButton(icon("more", "#475569"), "")
        more.setFixedWidth(30)
        more.setAccessibleName("대화 관리")
        more.setObjectName("flat")
        more.setToolTip("대화 관리")
        controls.addWidget(more)
        menu = QMenu(more)
        menu.addAction("이름 바꾸기",self.rename)
        menu.addAction("기록 다시 읽기",self.reload)
        menu.addSeparator()
        menu.addAction("이 대화 삭제",self.delete)
        more.clicked.connect(lambda:menu.exec(more.mapToGlobal(more.rect().bottomLeft())))
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.PlainText)
        self.error.setStyleSheet("color:#b42338;background:#fff1f2;border-radius:5px;padding:6px")
        self.error.hide()
        layout.addWidget(self.error)
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.setOpenExternalLinks(False)
        self.browser.anchorClicked.connect(self.detail)
        self.browser.setStyleSheet("QTextBrowser{border:none;background:transparent;color:#1e293b}")
        self.browser.document().setDefaultStyleSheet(
            "p {margin:4px 0 8px;line-height:140%} a {color:#1d4ed8}"
        )

    def problem(self, exc):
        self.error.setText("로컬 대화 기록 오류 · " + str(exc)[:160])
        self.error.show()

    def titles(self):
        sessions = self.store.sessions(self.root)
        self.selector.clear()
        for id_,title in sessions:
            self.selector.addItem(self.history_icon,title,id_)
            self.selector.setItemData(self.selector.count()-1,f"<qt>{safe(title)}</qt>",Qt.ToolTipRole)
        self.selector.setCurrentIndex(self.selector.findData(self.session))
        self.selector.setToolTip(f"<qt>이 논문의 이전 대화 열기<br>{safe(self.selector.currentText())}</qt>")

    def leave(self):
        p = self.panel
        p.stop_chat()
        if self.session is not None:
            if p.compose.toPlainText() or p.tray.images:
                self.drafts[self.session]=(p.compose.toPlainText(),list(p.tray.images))
            else:
                self.drafts.pop(self.session,None)
        self.session=None
        self.rows=[]
        self.numbers={}
        p.recall.load(False,set())
        p.compose.clear()
        p.tray.clear()
        self.browser.clear()
        self.selector.clear()
        self.selector.setToolTip("이 논문의 이전 대화 열기")
        p.stack.setCurrentIndex(0)

    def project(self, root):
        if root == self.root and self.session is not None:
            return
        self.leave()
        self.root=root
        self.reload()

    def reload(self):
        if not self.root:
            return
        try:
            if self.store is None:
                self.store=ChatStore()
            ids=[s[0] for s in self.store.sessions(self.root)]
            id_=self.session if self.session in ids else ids[0] if ids else self.store.create(self.root)
            self.load(id_)
        except ERRORS as e:
            self.problem(e)

    def load(self,id_):
        try:
            self.leave()
            self.store.activate(id_)
            rows=self.store.messages(id_)
            settings=self.store.recall_settings(id_)
            self.session=id_
            self.error.hide()
            self.titles()
            self.rows=rows
            self.numbers={im["id"]: im["number"] for im in all_images(rows)}
            self.panel.recall.load(*settings)
            for row in rows:
                self.display(row)
            text,images=self.drafts.pop(id_,("",[]))
            self.panel.compose.setPlainText(text)
            for image in images:
                self.panel.tray.add(image)
            self.browser.moveCursor(QTextCursor.End)
        except ERRORS as e:
            self.problem(e)

    def switch(self,index):
        id_=self.selector.itemData(index)
        if id_!=self.session:
            self.load(id_)

    def new(self):
        if self.session is None:
            self.reload()
            return
        try:
            self.load(self.store.create(self.root))
            self.panel.compose.setFocus()
        except ERRORS as e:
            self.problem(e)

    def rename(self):
        if self.session is None:
            return
        name,ok=QInputDialog.getText(self,"대화 이름","이름",text=self.selector.currentText())
        if ok and name.strip():
            try:
                self.store.rename(self.session,name.strip())
                self.titles()
            except ERRORS as e:
                self.problem(e)

    def delete(self):
        if self.session is None or QMessageBox.question(
                self,"대화 삭제","이 대화와 첨부 이미지를 로컬 기록에서 삭제할까요?\n되돌릴 수 없습니다.",
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
            return
        try:
            id_=self.session
            self.panel.stop_chat()
            self.store.delete(id_)
            self.leave()
            self.drafts.pop(id_,None)
            self.reload()
        except ERRORS as e:
            self.problem(e)

    def record(self,role,text,file,images=(),edits=(),recalled=(),paper=None):
        row=dict(id=None,role=role,text=text,file=file,images=[],edits=list(edits),recalled=list(recalled))
        if paper:
            row["paper"]=paper
        try:
            if self.session is None:
                raise ValueError("메뉴에서 ‘기록 다시 읽기’를 선택하세요.")
            row["id"]=self.store.append(self.session,role,text,file,list(images),list(edits),
                                        recalled=recalled,paper=paper)
        except ERRORS as e:
            self.problem(e)
            if role!="user":
                self.display(row)
            return False
        try:
            if images:
                row["images"]=self.store.attachments(row["id"])
            if role=="user":
                self.titles()
        except ERRORS as e:
            self.problem(e)
        self.rows.append(row)
        if role=="user":
            for im in row["images"]:
                self.numbers[im["id"]]=len(self.numbers)+1
            self.panel.recall.refresh()
        self.display(row)
        return True

    def context(self):
        history=[]
        for row in self.rows[-8:]:
            if row["role"] not in ("user","assistant"):
                continue
            item=dict(role=row["role"],text=row["text"][:4000],file=row["file"])
            if row["images"]:
                item["uploaded_images"]=[dict(number=self.numbers[im["id"]],name=im["name"])
                                         for im in row["images"] if im["id"] in self.numbers]
            if row.get("recalled"):
                item["referenced_images"]=[self.numbers[i] for i in row["recalled"] if i in self.numbers]
            if row.get("paper"):
                item["paper_figures"]=row["paper"]["figures"]
            if row["edits"]:
                item["proposed_text"]="\n".join(e["after"] for e in row["edits"])[:2500]
            history.append(item)
        return history

    def display(self,row):
        self.panel.stack.setCurrentIndex(1)
        who,color={"user":("나","#334155"),"assistant":("HCDS Paper Studio","#1d4ed8")}.get(
            row["role"],("알림","#92400e"))
        label=safe(row["file"])
        body=(f'<p style="margin-top:18px;margin-bottom:3px"><b style="color:{color}">{who}</b>'
              f' &nbsp; <span style="font-size:12px;color:#64748b">{label}</span></p>'
              f'<p style="white-space:pre-wrap">{safe(row["text"])}</p>')
        for image in row["images"]:
            url="folio:img/"+str(image["id"])
            thumb=QImage.fromData(image["thumb"])
            self.browser.document().addResource(QTextDocument.ImageResource,QUrl(url),thumb)
            number=self.numbers.get(image["id"],"?")
            body+=f'<p><a href="{url}"><img src="{url}"><br>#{number} · {safe(image["name"])}</a></p>'
        if row.get("recalled"):
            links=" &nbsp; ".join(f'<a href="folio:img/{i}">#{self.numbers[i]}</a>'
                                   for i in row["recalled"] if i in self.numbers)
            body+=f'<p style="color:#475569;font-size:12px">이전 그림 &nbsp; {links}</p>'
        if row.get("paper"):
            refs=row["paper"]
            note=f'논문 파일 {len(refs["files"])}개'
            for f in refs["figures"]:
                note+=f' · Figure {f["number"]} ({f["file"]}:{f["line"]})'
            body+=f'<p style="color:#475569;font-size:12px">{safe(note)}</p>'
        if row["edits"] and row["id"]:
            body+=f'<p><a href="folio:edits/{row["id"]}">수정 제안 {len(row["edits"])}개 보기</a></p>'
        self.browser.append(body)
        self.browser.moveCursor(QTextCursor.End)

    def detail(self,url):
        if url.scheme()!="folio":
            return
        try:
            kind,id_=url.path().split("/")
            id_=int(id_)
            if kind=="img" and any(im["id"]==id_ for r in self.rows for im in r["images"]):
                view_image(self,dict(self.store.image(id_),id=id_),self.panel.tray.add)
            if kind=="edits":
                edits=next((r["edits"] for r in self.rows if r["id"]==id_),[])
                dlg=QDialog(self)
                dlg.setWindowTitle("이전 수정 제안 · 읽기 전용")
                dlg.resize(620,440)
                box=QVBoxLayout(dlg)
                text=QTextBrowser()
                text.setHtml("".join(f'<p style="white-space:pre-wrap"><s style="color:#ad4949">'
                                     f'{safe(e["before"])}</s><br><span style="color:#07685e">'
                                     f'{safe(e["after"])}</span></p>' for e in edits))
                box.addWidget(text)
                dlg.exec()
                dlg.deleteLater()
        except ERRORS as e:
            self.problem(e)
