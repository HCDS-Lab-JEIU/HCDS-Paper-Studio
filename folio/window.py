import sys
import os
import re
import subprocess
from folio import ROOT
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QSettings, QSize, QTimer, QSaveFile, QIODevice, QSignalBlocker
from PySide6.QtGui import (QFont, QShortcut, QKeySequence, QTextCursor, QTextDocument, QColor,
                           QPalette, QPainter)
from PySide6.QtWidgets import (
    QApplication, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton, QSplitter,
    QTreeWidget, QTreeWidgetItem, QListWidget, QListWidgetItem, QMenu, QStackedWidget,
    QFileDialog, QInputDialog, QMessageBox as Msg, QLineEdit, QPlainTextDocumentLayout,
    QSizePolicy, QButtonGroup, QTabBar
)
from folio.editor.design import STYLE, icon, mono, Editor, Syntax
from folio.preview.preview import Preview, dependencies
from folio.preview.inverse import locate
from folio.preview import syncmap
from folio.assistant.assistant_panel import AssistantPanel
from folio.editor.edit_review import EditReview
from folio.paper.publish import publish

HERE = ROOT
SAMPLE = HERE / "The Geometry of Sound"
EXT = set(".tex .bib .sty .cls .bst .tikz .ltx .txt .md .csv .pgf .def .clo .bbx .cbx .dat".split())
ATTACH = {".png", ".jpg", ".jpeg", ".webp", ".pdf"}
FIG = ATTACH | {".eps", ".svg"}
ROLE = Qt.UserRole
TEMPLATE = r"""\documentclass[11pt]{article}
\usepackage{xeCJK}
\IfFontExistsTF{Malgun Gothic}
  {\setCJKmainfont{Malgun Gothic}}
  {\setCJKmainfont{Noto Serif CJK KR}}

\title{TITLE}
\author{}
\date{}

\begin{document}
\maketitle

\section{Introduction}


\end{document}
"""


def layout(parent, name="", vertical=False, margin=(0,0,0,0), spacing=0, height=None):
    w = QWidget()
    w.setObjectName(name)
    box = (QVBoxLayout if vertical else QHBoxLayout)(w)
    box.setContentsMargins(*margin)
    box.setSpacing(spacing)
    if height:
        w.setFixedHeight(height)
    parent.addWidget(w)
    return w, box


class PathLabel(QLabel):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().color(QPalette.WindowText))
        text = self.fontMetrics().elidedText(self.text(), Qt.ElideMiddle, self.width())
        painter.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, text)


def label(box, text, style="muted", path=False):
    w = PathLabel(text) if path else QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(style)
    box.addWidget(w)
    return w


def button(box, symbol, text, slot, style="flat", tip=None):
    b = QPushButton(("  " if symbol and text else "") + text)
    b.setObjectName(style)
    if symbol:
        b.setIcon(icon(symbol, {"primary":"white","accent":"#2563eb","activity":"#e4edff",
                                "modelStatus":"white"}.get(style,"#536881")))
        b.setIconSize(QSize(17,17))
    b.setCursor(Qt.PointingHandCursor)
    b.setToolTip(tip or text)
    b.setAccessibleName(tip or text)
    b.clicked.connect(lambda:slot())
    box.addWidget(b)
    return b


def file_icon(path):
    ext = path.suffix.lower()
    if ext in FIG:
        return icon("image", "#ae5a16")
    if ext == ".tex":
        return icon("tex", "#2563eb")
    if ext == ".bib":
        return icon("bib", "#7c44bf")
    return icon("file")


def remote_label(root):
    if not (root/".git").exists():
        return "로컬 프로젝트"
    try:
        raw = subprocess.check_output(["git","-C",str(root),"remote","get-url","origin"],
                                      stderr=subprocess.DEVNULL,timeout=3,
                                      creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).decode().strip()
        u = urlsplit(raw)
        if u.hostname:
            return u.hostname + u.path
        return "Git · " + raw.split("@")[-1].split("?")[0] if re.fullmatch(r"[\w.-]+@[\w.-]+:[\w./-]+",raw) else "Git 프로젝트"
    except Exception:
        return "Git · origin 확인 필요"


class Buffer:
    def __init__(self,path):
        self.raw = path.read_bytes()
        self.codec = "utf-8-sig" if self.raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        self.doc = QTextDocument()
        self.doc.setDocumentLayout(QPlainTextDocumentLayout(self.doc))
        self.doc.setDocumentMargin(14)
        self.doc.setDefaultFont(mono(15))
        self.doc.setPlainText(self.raw.decode(self.codec))
        self.syntax = Syntax(self.doc)
        self.doc.setModified(False)
        self.cursor = QTextCursor(self.doc)
        self.scroll = 0

    def save(self,path):
        if path.resolve() != path or path.read_bytes() != self.raw:
            raise ValueError(f"{path.name} 파일이 외부에서 바뀌었습니다. 편집 내용을 복사해 보관한 뒤 다시 여세요.")
        content = self.doc.toRawText().replace("\u2029","\n")
        if b"\r\n" in self.raw:
            content = content.replace("\n","\r\n")
        data = content.encode(self.codec)
        f = QSaveFile(str(path))
        if not f.open(QIODevice.WriteOnly) or f.write(data) != len(data) or not f.commit():
            raise OSError(f.errorString())
        self.raw = data
        self.doc.setModified(False)


class Window(QWidget):
    def __init__(self, settings=None):
        super().__init__()
        self.setObjectName("base")
        self.setWindowIcon(icon("logo"))
        self.setWindowTitle("HCDS Paper Studio")
        # Keep the original registry key for saved projects and chat views.
        self.settings = settings or QSettings("FolioStudio","Folio")
        self.root = self.path = self.main = None
        self.buffers = {}
        self.items = {}
        self.editor = Editor()
        self.ai = AssistantPanel(self.editor, self.settings)
        self.preview = Preview()
        self.ai.paper.bind(self.preview)
        self.preview.main_selector.clicked.connect(self.pick_main)
        self.preview.openFile.connect(self.open_file)
        self.preview.jump.connect(self.jump_source)
        self.preview.syncJump.connect(self.sync_source)
        self.editor.paragraphClicked.connect(self.jump_pdf)
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0,0,0,0)
        shell.setSpacing(0)
        _, outer = layout(shell)
        activity, actions = layout(outer,"activity",True)
        activity.setFixedWidth(50)
        mark = label(actions,"")
        mark.setFixedHeight(58)
        mark.setAlignment(Qt.AlignCenter)
        mark.setPixmap(icon("logo").pixmap(30,30))
        def tool(symbol, fn, tip):
            b = button(actions,symbol,"",fn,"activity",tip)
            b.setIconSize(QSize(22,22))
            b.setFixedHeight(47)
            return b
        self.explorer = tool("explorer",self.toggle_side,"파일 탐색기  Ctrl+B")
        self.explorer.setCheckable(True)
        self.explorer.setChecked(True)
        tool("find",self.show_find,"찾기 및 바꾸기  Ctrl+F")
        tool("graph",lambda:self.mode("graph"),"소스 그래프  Ctrl+2")
        tool("ai",lambda:self.mode("ai"),"에이전트  Ctrl+3")
        actions.addStretch()
        tool("help",self.help,"사용 안내")
        tool("settings",self.ai.models.open_picker,"Codex 모델 · 추론 수준  Ctrl+,")
        self.rail, side = layout(outer,"rail",True)
        self.rail.setFixedWidth(224)
        _, head = layout(side,margin=(16,0,8,0),spacing=5,height=58)
        label(head,"HCDS","brand")
        label(head,"Paper Studio","brandName")
        head.addStretch()
        button(head,"panel","",self.toggle_side,tip="사이드바 접기  Ctrl+B")
        _, nav = layout(side,vertical=True,margin=(7,0,8,10))
        button(nav,"new","새 논문",self.new_project,"nav","새 논문  Ctrl+N")
        button(nav,"folder","폴더 열기",self.choose,"nav","폴더 열기  Ctrl+O")
        self.recent_btn = button(nav,"history","최근 프로젝트",self.recent,"nav")
        _, row = layout(side,"sideHeader",margin=(16,0,8,0),height=36)
        label(row,"프로젝트 파일","section")
        row.addStretch()
        button(row,"plus","",self.add_file,tip="소스 파일 추가")
        self.more = button(row,"more","",self.project_menu,tip="프로젝트 설정")
        self.tree = QTreeWidget()
        self.tree.setObjectName("tree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(13)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tree.itemClicked.connect(self.tree_click)
        self.tree.itemActivated.connect(self.tree_click)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.figure_menu)
        side.addWidget(self.tree,3)
        _, row = layout(side,"sideHeader",margin=(16,0,8,0),height=36)
        label(row,"현재 파일 목차","section")
        self.sections = QListWidget()
        self.outline_icon = icon("outline","#7790ba")
        self.sections.setIconSize(QSize(13,13))
        self.sections.setObjectName("sections")
        self.sections.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sections.itemClicked.connect(self.goto)
        side.addWidget(self.sections,2)
        _, center = layout(outer,"pane",True)
        _, bar = layout(center,"bar",margin=(16,0,14,0),spacing=10,height=58)
        label(bar,"").setPixmap(icon("folder").pixmap(20,20))
        self.title = label(bar,"","title",path=True)
        self.title.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Preferred)
        self.title.setMinimumWidth(60)
        self.badge = label(bar,"","badge")
        self.badge.setFixedHeight(25)
        bar.addStretch()
        button(bar,"save","저장",self.save_all,tip="모두 저장  Ctrl+S")
        button(bar,"export","PDF 내보내기",self.preview.export_pdf,"outline")
        button(bar,"publish","게시",self.post,"primary","Git 또는 Overleaf에 게시")
        split = QSplitter()
        split.setChildrenCollapsible(False)
        split.setHandleWidth(3)
        center.addWidget(split,1)
        left, src = layout(split,"pane",True)
        left.setMinimumWidth(350)
        _, row = layout(src,"fileRow",height=40)
        self.files = QTabBar()
        self.files.setFixedHeight(40)
        self.files.setObjectName("files")
        self.files.setAccessibleName("열린 파일")
        self.files.setExpanding(False)
        self.files.setDrawBase(False)
        self.files.setUsesScrollButtons(True)
        self.files.setElideMode(Qt.ElideMiddle)
        self.files.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.files.currentChanged.connect(lambda i:self.open_file(self.files.tabData(i)))
        self.files.tabCloseRequested.connect(self.close_file)
        row.addWidget(self.files,1)
        self.main_btn = button(row,"down","",self.file_menu,tip="파일 전환 · 메인 문서 설정")
        _, row = layout(src,"bar",margin=(15,0,9,0),spacing=5,height=39)
        label(row,"").setPixmap(icon("code").pixmap(16,16))
        self.filename = label(row,"",path=True)
        self.filename.setMinimumWidth(40)
        row.addStretch()
        button(row,"find","",self.show_find,tip="찾기 및 바꾸기  Ctrl+F")
        self.write_btn = button(row,"ai","글쓰기 도구",self.writing,"accent")
        self.search, fields = layout(src,"bar",True,(12,6,12,6),4)
        _, row = layout(fields)
        self.find = QLineEdit()
        self.find.setPlaceholderText("찾을 문자열 · 대소문자 구분")
        self.find.returnPressed.connect(self.find_next)
        row.addWidget(self.find)
        button(row,None,"다음",self.find_next)
        button(row,"close","",self.hide_find,tip="찾기 닫기")
        _, row = layout(fields)
        self.replace = QLineEdit()
        self.replace.setPlaceholderText("바꿀 문자열")
        row.addWidget(self.replace)
        button(row,None,"바꾸기",self.replace_one)
        button(row,None,"모두",self.replace_all)
        self.search.hide()
        esc = QShortcut(QKeySequence("Esc"),self.search)
        esc.setContext(Qt.WidgetWithChildrenShortcut)
        esc.activated.connect(self.hide_find)
        self.editor.review = EditReview(self.editor, self.settings, self.ai.models)
        src.addWidget(self.editor.review)
        src.addWidget(self.editor,1)
        src.addWidget(self.ai.suggestion)
        _, row = layout(shell,"status",margin=(14,0,10,0),spacing=16,height=30)
        self.saved = label(row,"","state")
        row.addStretch()
        self.pos = label(row,"","state")
        self.language = label(row,"","state")
        self.model_btn = button(row,"settings","",self.ai.models.open_picker,"modelStatus",
                                "Codex 모델 · 추론 수준  Ctrl+,")
        self.ai.models.changed.connect(self.model_status)
        self.model_status()
        self.ai.auto_button.setObjectName("auto")
        self.ai.auto_button.setIcon(icon("ai","white"))
        self.ai.auto_button.setCursor(Qt.PointingHandCursor)
        row.addWidget(self.ai.auto_button)
        right, dest = layout(split,"pane",True)
        right.setMinimumWidth(372)
        _, tabs = layout(dest,"bar",height=40)
        self.group = QButtonGroup(self)
        self.tabs = {}
        self.pages = QStackedWidget()
        self.pages.addWidget(self.preview)
        self.pages.addWidget(self.ai)
        dest.addWidget(self.pages,1)
        for key,sym,name in [("pdf","file","미리보기"),("graph","graph","소스 그래프"),("ai","ai","에이전트")]:
            b = button(tabs,sym,name,lambda k=key:self.mode(k),"tab")
            b.setCheckable(True)
            b.setFixedHeight(40)
            self.group.addButton(b)
            self.tabs[key]=b
        tabs.addStretch()
        self.mode("pdf")
        split.setSizes([520,580])
        self.editor.cursorPositionChanged.connect(self.position)
        self.editor.textChanged.connect(self.changed)
        self.outline_timer = QTimer(self,singleShot=True,interval=180)
        self.outline_timer.timeout.connect(self.outline)
        for seq,fn in [("Ctrl+S",self.save_all),("Ctrl+O",self.choose),("Ctrl+N",self.new_project),
                       ("Ctrl+B",self.toggle_side),("Ctrl+F",self.show_find),("Ctrl+H",self.show_find),
                       ("Ctrl+,",self.ai.models.open_picker),
                       ("Ctrl+Tab",lambda:self.cycle_file(1)),("Ctrl+Shift+Tab",lambda:self.cycle_file(-1)),
                       ("Ctrl+W",lambda:self.close_file(self.files.currentIndex())),
                       ("Ctrl+1",lambda:self.mode("pdf")),("Ctrl+2",lambda:self.mode("graph")),
                       ("Ctrl+3",lambda:self.mode("ai")),("F5",self.preview.refresh)]:
            QShortcut(QKeySequence(seq),self).activated.connect(fn)
        area = QApplication.primaryScreen().availableGeometry()
        if area.width()<1080:
            self.toggle_side()
        self.resize(min(1460,area.width()-40), min(900,area.height()-70))

    def toggle_side(self):
        show = self.rail.isHidden()
        self.rail.setVisible(show)
        self.explorer.setChecked(show)

    def model_status(self):
        name = self.ai.models.summary()
        self.model_btn.setText("  " + self.model_btn.fontMetrics().elidedText(name,Qt.ElideMiddle,230))
        self.model_btn.setToolTip(name+"\nCodex 모델 · 추론 수준  Ctrl+,")

    def mode(self,key):
        self.tabs[key].setChecked(True)
        self.pages.setCurrentIndex(int(key=="ai"))
        if key!="ai":
            self.preview.set_mode(key)

    def menu(self,anchor,actions):
        m = QMenu(self)
        for text,fn in actions:
            if fn is None:
                m.addSeparator()
            else:
                m.addAction(text.replace("&","&&"),fn)
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        m.deleteLater()

    def writing(self):
        self.menu(self.write_btn,[("영어 문법 검사",lambda:self.ai.action("grammar")),
            ("한국어 → 영어",lambda:self.ai.action("translate")),
            ("다음 문장 제안     Ctrl+Space",lambda:self.ai.action("next")),
            ("에이전트와 대화",lambda:self.mode("ai"))])

    def recents(self):
        return self.settings.value("recent",[],type=list)

    def recent(self):
        self.menu(self.recent_btn,[(Path(p).name+"   ·   "+str(Path(p).parent),
                                   lambda checked=False,p=p:self.project(Path(p))) for p in self.recents()]
                  +[("예제 열기",lambda:self.project(SAMPLE))])

    def project_menu(self):
        self.menu(self.more,[("메인 문서 선택",self.pick_main),("디스크에서 다시 열기",lambda:self.project(self.root)),
                             ("다음에 열 때 폴더 신뢰 다시 확인",self.forget_trust),
                             ("프로젝트 위치와 원격 주소",lambda:Msg.information(self,"프로젝트",self.title.toolTip()))])

    def file_menu(self):
        self.menu(self.main_btn,[("메인 문서 선택",self.pick_main),("",None)]+
                  [(str(p.relative_to(self.root)),lambda checked=False,p=p:self.open_file(p))
                   for p in self.items if p.suffix.lower() in EXT])

    def choose(self):
        p = QFileDialog.getExistingDirectory(self,"신뢰할 수 있는 논문 폴더 열기",str(HERE.parent))
        if p:
            self.project(Path(p))

    def new_project(self):
        title,ok = QInputDialog.getText(self,"새 논문","논문 제목")
        if not ok or not title.strip():
            return
        parent = QFileDialog.getExistingDirectory(self,"논문 폴더를 만들 위치",str(HERE.parent))
        if not parent or not self.leave():
            return
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]',"-",title.strip()).strip(". ")
        if not name:
            return
        root = Path(parent)/name
        try:
            root.mkdir()
            special = {"\\":r"\textbackslash{}", "~":r"\textasciitilde{}", "^":r"\textasciicircum{}"}
            escaped = "".join(special.get(c,"\\"+c if c in "%&#_${}" else c) for c in title)
            (root/"main.tex").write_text(TEMPLATE.replace("TITLE",escaped),encoding="utf-8")
            self.project(root,confirmed=True)
        except OSError as e:
            self.error(e)

    def error(self,e):
        Msg.warning(self,"HCDS Paper Studio",str(e))

    def sources(self,root):
        result=[]
        for folder,dirs,files in os.walk(root):
            here = Path(folder)
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("node_modules","__pycache__")
                             and (here/d).resolve()==here/d and not (here/d/".git").exists())
            for name in sorted(files):
                p=here/name
                if not name.startswith(".") and p.suffix.lower() in EXT|FIG and p.resolve()==p:
                    result.append(p)
        return result

    def forget_trust(self):
        self.settings.remove("trusted/"+str(self.root))
        self.settings.sync()

    def remember_chat_view(self):
        if self.root and self.path:
            key="chatView/"+str(self.root)
            if self.tabs["ai"].isChecked():
                self.settings.setValue(key,str(self.path))
            else:
                self.settings.remove(key)

    def project(self,root,confirmed=False,preferred=None):
        root=root.resolve()
        remote=remote_label(root)
        if not root.is_dir():
            return False
        stat=root.stat()
        identity=f"{stat.st_dev}/{stat.st_ino}/{remote}"
        key="trusted/"+str(root)
        ask=not confirmed and root!=SAMPLE and self.settings.value(key)!=identity
        if ask and Msg.question(self,"프로젝트 열기",
                f"{root}\n{remote}\n\n이 폴더를 신뢰하고 다음부터 확인 없이 LaTeX를 실행할까요?",
                Msg.Yes|Msg.No,Msg.No)!=Msg.Yes:
            return False
        if not confirmed and not self.leave():
            return False
        self.remember_chat_view()
        try:
            paths=self.sources(root)
            tex=[p for p in paths if p.suffix.lower()==".tex"]
            if not tex:
                raise ValueError("이 폴더에 .tex 문서가 없습니다. 새 논문을 만들거나 논문 폴더를 선택하세요.")
            main=Path(self.settings.value("main/"+str(root),str(root/"main.tex")))
            if main not in tex:
                main=next((p for p in tex if b"\\documentclass" in p.read_bytes()[:8192]),tex[0])
            chat_file=self.settings.value("chatView/"+str(root),"",type=str)
            first=preferred or (Path(chat_file) if chat_file else main)
            if first not in paths or first.suffix.lower() not in EXT:
                first=main
            buffer=Buffer(first)
        except Exception as e:
            self.error(e)
            return False
        if ask or (confirmed and preferred is None):
            self.settings.setValue(key,identity)
            self.settings.sync()
        self.preview.reset()
        old=self.buffers
        self.root,self.main,self.path=root,main,None
        self.buffers={first:buffer}
        with QSignalBlocker(self.files):
            while self.files.count():
                self.files.removeTab(self.files.count()-1)
        self.title.setText(root.name)
        self.title.setToolTip(f"{root}\n{remote}")
        self.badge.setText("예제" if root==SAMPLE else "Overleaf" if remote.startswith("git.overleaf.com/") else
                           "Git" if (root/".git").exists() else "로컬")
        self.badge.setToolTip(remote)
        self.settings.setValue("recent",([str(root)]+[p for p in self.recents() if p!=str(root)])[:10])
        self.populate(paths)
        self.open_file(first)
        self.mode("ai" if chat_file else "pdf")
        return True

    def populate(self,paths):
        self.tree.clear()
        self.items={}
        folders={self.root:self.tree.invisibleRootItem()}
        def folder(p):
            if p not in folders:
                item=QTreeWidgetItem(folder(p.parent),[p.name])
                item.setIcon(0,icon("folder"))
                folders[p]=item
            return folders[p]
        for p in sorted(paths,key=lambda p:(p!=self.main,str(p).lower())):
            item=QTreeWidgetItem(folder(p.parent),[p.name])
            item.setIcon(0,file_icon(p))
            if p==self.main:
                bold = QFont(self.tree.font())
                bold.setBold(True)
                item.setFont(0,bold)
            item.setData(0,ROLE,p)
            item.setToolTip(0,str(p.relative_to(self.root))+(" · 메인 문서" if p==self.main else ""))
            self.items[p]=item
        self.tree.setRootIsDecorated(len(folders)>1)
        if self.path in self.items:
            self.tree.setCurrentItem(self.items[self.path])

    def pick_main(self):
        names=[str(p.relative_to(self.root)) for p in self.items if p.suffix.lower()==".tex"]
        current=str(self.main.relative_to(self.root))
        name,ok=QInputDialog.getItem(self,"미리보기 문서 선택","컴파일할 메인 TeX 파일",names,
                                     names.index(current) if current in names else 0,False)
        if ok:
            self.main=self.root/name
            self.settings.setValue("main/"+str(self.root),str(self.main))
            self.populate(list(self.items))
            self.changed()

    def add_file(self):
        name,ok=QInputDialog.getText(self,"파일 추가","프로젝트 안의 파일명 (예: sections/method.tex)")
        if not ok or not name:
            return
        try:
            rel=Path(name)
            p=self.root/rel
            if (rel.anchor or any(x.startswith(".") or x.endswith((" ",".")) or ":" in x for x in rel.parts)
                or p.resolve()!=p or p.suffix.lower() not in EXT or
                any((d/".git").exists() for d in p.parents if self.root in d.parents)):
                raise ValueError("프로젝트 안의 소스 파일 경로를 입력하세요.")
            p.parent.mkdir(parents=True,exist_ok=True)
            with p.open("x",encoding="utf-8"):
                pass
            self.populate(self.sources(self.root))
            self.open_file(p)
            self.preview.refresh()
        except Exception as e:
            self.error(e)

    def tree_click(self,item,column):
        p=item.data(0,ROLE)
        if p:
            self.open_file(p)

    def figure_menu(self,pos):
        item=self.tree.itemAt(pos)
        p=item.data(0,ROLE) if item else None
        if not p or p.suffix.lower() not in ATTACH:
            return
        menu=QMenu(self)
        attach=menu.addAction("에이전트에 이미지 첨부")
        if menu.exec(self.tree.viewport().mapToGlobal(pos)) == attach:
            self.mode("ai")
            self.ai.tray.add_file(p)
            self.ai.compose.setFocus()
        self.tree.setCurrentItem(self.items[self.path])
        menu.deleteLater()

    def jump_pdf(self,pos):
        if not self.path or self.path.suffix.lower()!=".tex":
            return
        source=self.editor.toPlainText()
        index=len(source.encode("utf-16-le")[:2*pos].decode("utf-16-le","ignore"))
        self.mode("pdf")
        view=self.preview.view
        if not view.sync_forward(str(self.path.relative_to(self.root)),source,index):
            view.forward(source,index)

    def sync_source(self,location,before,after):
        box,hit=location
        p=self.root/box.file
        if p not in self.items or p.resolve()!=p or p.suffix.lower()!=".tex":
            return self.preview.jump_failed()
        try:
            source=(self.buffers[p].doc.toPlainText() if p in self.buffers
                    else p.read_text(encoding="utf-8-sig"))
        except (OSError,UnicodeError):
            return self.preview.jump_failed()
        lines=source.split("\n")
        line=box.line
        if line>len(lines) or self.preview.view.sync()[0].get(box.file)!=syncmap.digest(source):
            return self.jump_source(before,after)
        a,b,math=syncmap.span(source,line)
        if math:
            group=[r for r in self.preview.view.sync()[1] if r.file==box.file and a<=r.line<=b]
            line=syncmap.math_rows(source,a,b,group).get(box,line)
        while line>1 and not lines[line-1].strip():
            line-=1
        text=lines[line-1]
        found=locate({p:text},before,after)
        col=found[1] if found else len(text)-len(text.lstrip())
        if hit and not math:
            view=self.preview.view
            targets=[r for r in view.sync()[1] if r.file==box.file and r.line==box.line]
            columns=view.columns(targets,text)
            col=next((c[0] for c in columns if c[1]==hit),col)
        pos=sum(len(s)+1 for s in lines[:line-1])+col
        self.move_source(p,source,pos)

    def jump_source(self,before,after):
        sources={}
        for p,*_ in dependencies(*self.preview._source):
            if p not in self.items or p.suffix.lower()!=".tex" or p in sources:
                continue
            try:
                sources[p]=(self.buffers[p].doc.toPlainText() if p in self.buffers
                            else p.read_text(encoding="utf-8-sig"))
            except (OSError,UnicodeError):
                continue
        hit=locate(sources,before,after)
        if hit is None:
            self.preview.jump_failed()
            return
        p,pos=hit
        self.move_source(p,sources[p],pos)

    def move_source(self,p,source,pos):
        self.open_file(p)
        if self.path==p:
            cursor=self.editor.textCursor()
            cursor.setPosition(len(source[:pos].encode("utf-16-le"))//2)
            self.editor.setTextCursor(cursor)
            self.editor.centerCursor()
            self.editor.setFocus()

    def open_file(self,path):
        path=Path(path)
        if path==self.path or (path not in self.items and path not in self.buffers):
            return
        if path.suffix.lower() not in EXT:
            self.mode("graph")
            self.tree.setCurrentItem(self.items[self.path])
            return
        try:
            if path not in self.buffers:
                self.buffers[path]=Buffer(path)
        except Exception as e:
            self.error(e)
            return
        if self.path:
            cur=self.buffers[self.path]
            cur.cursor=self.editor.textCursor()
            cur.scroll=self.editor.verticalScrollBar().value()
        self.path=path
        buf=self.buffers[path]
        self.editor.blockSignals(True)
        self.editor.review.hide_tip()
        self.editor.setDocument(buf.doc)
        self.editor.review.restore(path)
        self.editor.setTextCursor(buf.cursor)
        self.editor.verticalScrollBar().setValue(buf.scroll)
        self.editor.blockSignals(False)
        self.editor.highlight()
        self.ai.reset(path,self.root)
        self.ai.moved()
        if path in self.items:
            self.tree.setCurrentItem(self.items[path])
            self.tree.scrollToItem(self.items[path])
        self.filename.setText("  ›  ".join(path.relative_to(self.root).parts))
        ext=path.suffix.lower()
        self.language.setText("UTF-8     "+{".tex":"LaTeX",".bib":"BibTeX"}.get(ext,ext[1:].upper()))
        with QSignalBlocker(self.files):
            index=list(self.buffers).index(path)
            if index==self.files.count():
                self.files.addTab(file_icon(path), path.name.replace("&","&&"))
                self.files.setTabData(index,path)
                self.files.setTabToolTip(index,str(path.relative_to(self.root)))
                self.add_close_button(index,path)
            self.files.setCurrentIndex(index)
        self.editor.setFocus()
        self.position()
        self.changed()
        self.outline()

    def add_close_button(self, index, path):
        close = QPushButton(icon("close"),"")
        close.setFixedSize(20,20)
        close.setIconSize(QSize(14,14))
        close.setObjectName("closeTab")
        close.setToolTip("탭 닫기")
        close.setAccessibleName(f"{path.name} 닫기")
        close.setCursor(Qt.PointingHandCursor)
        close.clicked.connect(lambda:self.close_file(list(self.buffers).index(path)))
        self.files.setTabButton(index,QTabBar.RightSide,close)
        self.files.tabButton(0,QTabBar.RightSide).setVisible(self.files.count()>1)

    def cycle_file(self, delta):
        if self.files.count():
            self.files.setCurrentIndex((self.files.currentIndex()+delta)%self.files.count())

    def close_file(self, index):
        # Keep one document attached to the editor and the writing tools.
        if self.files.count()<2 or not 0<=index<self.files.count():
            return
        path=self.files.tabData(index)
        buf=self.buffers[path]
        if buf.doc.isModified():
            answer=Msg.question(self,"탭 닫기",f"{path.relative_to(self.root)} 변경 내용을 저장할까요?",
                                Msg.Save|Msg.Discard|Msg.Cancel,Msg.Save)
            if answer==Msg.Save:
                if not self.save_files([path]):
                    return
            elif answer!=Msg.Discard:
                return
        elif not self.editor.review.persist(buf.doc):
            return
        if path==self.path:
            neighbor=index+1 if index+1<self.files.count() else index-1
            self.open_file(self.files.tabData(neighbor))
        with QSignalBlocker(self.files):
            self.files.removeTab(index)
            if self.files.count()==1:
                self.files.tabButton(0,QTabBar.RightSide).hide()
        del self.buffers[path]
        if path in self.items:
            self.items[path].setText(0,path.name)
        self.changed()

    def position(self):
        c=self.editor.textCursor()
        self.pos.setText(f"{c.blockNumber()+1}행  {c.positionInBlock()+1}열")

    def dirty(self):
        return [p for p,b in self.buffers.items() if b.doc.isModified()]

    def changed(self):
        if not self.path:
            return
        dirty=self.dirty()
        self.saved.setText(f"●  미저장 {len(dirty)}" if dirty else "✓  저장됨")
        self.setWindowTitle(("● " if dirty else "")+self.path.name+"  ·  HCDS Paper Studio")
        self.filename.setToolTip(f"{self.path}\n메인 문서  {self.main.name}")
        for i,p in enumerate(self.buffers):
            text=("●  " if p in dirty else "")+p.name.replace("&","&&")
            if self.files.tabText(i)!=text:
                self.files.setTabText(i,text)
            if p in self.items:
                self.items[p].setText(0,p.name+("  •" if p in dirty else ""))
        self.outline_timer.start()
        self.preview.update_source(self.root,self.main,{p:self.buffers[p].doc.toRawText().replace("\u2029","\n") for p in dirty})

    def outline(self):
        self.sections.clear()
        for n,line in enumerate(self.editor.toPlainText().split("\n")):
            m=re.search(r"\\(chapter|(?:sub)*section|part|title)\*?(?:\[.*?\])?\{(.+)\}",line.split("%")[0])
            if m or line.strip()==r"\begin{abstract}":
                title=m[2] if m else "Abstract"
                indent="   "*m[1].count("sub") if m else ""
                item=QListWidgetItem(f" {indent} {title}",self.sections)
                item.setIcon(self.outline_icon)
                item.setToolTip(title)
                item.setData(ROLE,n)

    def goto(self,item):
        self.editor.setTextCursor(QTextCursor(self.editor.document().findBlockByNumber(item.data(ROLE))))
        self.editor.centerCursor()
        self.editor.setFocus()

    def save_all(self):
        return self.save_files(self.dirty())

    def save_files(self, paths):
        try:
            for p in paths:
                self.buffers[p].save(p)
                if not self.editor.review.persist(self.buffers[p].doc):
                    return False
                self.preview.saved(p,self.buffers[p].doc.toRawText().replace("\u2029","\n"))
            return True
        except Exception as e:
            self.error(e)
            return False
        finally:
            self.changed()

    def leave(self):
        for buf in self.buffers.values():
            if not buf.doc.isModified() and not self.editor.review.persist(buf.doc):
                return False
        if not self.dirty():
            return True
        answer=Msg.question(self,"미저장 파일","수정한 파일을 모두 저장할까요?",
                            Msg.Save|Msg.Discard|Msg.Cancel,Msg.Save)
        return answer==Msg.Discard or (answer==Msg.Save and self.save_all())

    def post(self):
        if self.dirty() and (Msg.question(self,"게시 준비","수정한 파일을 모두 로컬에 저장할까요?")!=Msg.Yes or not self.save_all()):
            return
        self.ai.dismiss()
        publish(self,self.root,self.main)
        if not self.dirty():
            try:
                paths=self.sources(self.root)
                if self.main not in paths or any(
                    p not in paths or p.read_bytes()!=b.raw for p,b in self.buffers.items()
                ):
                    self.project(self.root,confirmed=True,preferred=self.path)
                else:
                    self.populate(paths)
                    self.changed()
                    self.preview.refresh()
            except OSError as e:
                self.error(e)

    def show_find(self):
        self.search.show()
        self.find.setFocus()
        self.find.selectAll()

    def hide_find(self):
        self.search.hide()
        self.editor.setFocus()

    def find_next(self):
        if not self.find.text():
            return
        c=self.editor.textCursor()
        if not self.editor.find(self.find.text(),QTextDocument.FindCaseSensitively):
            self.editor.moveCursor(QTextCursor.Start)
            if not self.editor.find(self.find.text(),QTextDocument.FindCaseSensitively):
                self.editor.setTextCursor(c)
                QApplication.beep()

    def replace_one(self):
        c=self.editor.textCursor()
        if c.hasSelection() and c.selectedText()==self.find.text():
            c.insertText(self.replace.text())
        self.find_next()

    def replace_all(self):
        if not self.find.text():
            return
        doc=self.editor.document()
        edit=QTextCursor(doc)
        edit.beginEditBlock()
        c=QTextCursor(doc)
        while True:
            c=doc.find(self.find.text(),c,QTextDocument.FindCaseSensitively)
            if c.isNull():
                break
            c.insertText(self.replace.text())
        edit.endEditBlock()

    def closeEvent(self,event):
        if not self.leave():
            event.ignore()
            return
        self.editor.blockSignals(True)
        self.outline_timer.stop()
        self.editor.review.stop()
        self.remember_chat_view()
        self.settings.sync()
        self.ai.stop_chat()
        if self.ai.threads.store:
            self.ai.threads.store.close()
            self.ai.threads.store=None
        for panel in (self.preview,self.ai):
            if hasattr(panel,"shutdown"):
                panel.shutdown()
        event.accept()

    def help(self):
        Msg.information(self,"HCDS Paper Studio 사용 안내",
            "Ctrl+N 새 논문    Ctrl+O 폴더 열기    Ctrl+S 모두 저장\n"
            "Ctrl+F 찾기·바꾸기    Ctrl+B 사이드바    Ctrl+1 / 2 / 3 패널 전환\n"
            "Ctrl+Tab 다음 파일    Ctrl+Shift+Tab 이전 파일    Ctrl+W 탭 닫기\n"
            "Ctrl+, Codex 모델 및 추론 수준 설정\n"
            "Ctrl+Space 다음 문장    Tab 제안 적용    Esc 제안 닫기\n\n"
            "미리보기는 저장 전에도 갱신됩니다. F5로 다시 컴파일합니다. 파일 탭 오른쪽 메뉴에서 메인 문서를 바꿀 수 있습니다.\n\n"
            "AI 기능에는 Codex 로그인이 필요합니다. 자동 제안은 아래쪽 상태 표시줄에서 켭니다.\n\n"
            "에이전트에 이미지를 붙여넣거나 파일 목록에서 그림을 우클릭해 첨부하세요. "
            "이전 대화는 에이전트 위쪽 목록에서 열 수 있습니다.\n\n"
            "게시는 기존 Git 저장소에서 사용합니다. Overleaf는 Git 연동이 활성화된 프로젝트의 로컬 복제본을 여세요.")


def application():
    app=QApplication.instance() or QApplication(sys.argv)
    app.setApplicationDisplayName("HCDS Paper Studio")
    app.setStyle("Fusion")
    app.setPalette(app.style().standardPalette())
    font=QFont()
    font.setFamilies(["Segoe UI","Noto Sans KR","Malgun Gothic"])
    font.setPixelSize(13)
    app.setFont(font)
    app.setStyleSheet(STYLE)
    return app


def check_pdf(app, report=None):
    """Run the release smoke test without reading the user's recent papers or chat."""
    import tempfile
    import time
    from folio.assistant.assistant_panel import chat_guide
    from folio.assistant.chat_store import ChatStore

    try:
        with tempfile.TemporaryDirectory() as folder:
            win = Window(QSettings(str(Path(folder)/"test.ini"), QSettings.IniFormat))
            win.setAttribute(Qt.WA_DontShowOnScreen)
            win.ai.threads.store = ChatStore(":memory:")
            preview = win.preview
            preview._cache_path = lambda: Path(folder)/"preview.pdf"
            def fail(error):
                raise RuntimeError(str(error))
            win.error = fail
            try:
                if "Figure 1" not in chat_guide() or not win.project(SAMPLE, confirmed=True):
                    raise RuntimeError("Missing agent guide or bundled example.")
                win.show()
                deadline = time.monotonic()+320
                while not preview._pdf:
                    app.processEvents()
                    if preview._log and not preview._pdf:
                        raise RuntimeError(preview._log)
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Preview timed out.")
                    time.sleep(.01)
                text = "".join(preview.doc.getAllText(0).text().split())
                if (preview.doc.pageCount()!=1 or "TheGeometryofSound" not in text
                    or preview.labels.get("fig:beats")!=("1","1")
                    or preview.doc.render(0,QSize(384,512)).isNull()):
                    raise RuntimeError("Unexpected sample text, figure number, page count or rendering.")
            finally:
                win.close()
        status, message = 0, "OK: sample PDF rendered, Figure 1 and agent guide verified."
    except Exception as exc:
        status, message = 1, str(exc)
    if report:
        # Windowed executables do not have stdout. Never overwrite an existing file.
        try:
            with open(report,"x",encoding="utf-8") as output:
                output.write(message)
        except OSError:
            return 2
    if sys.stdout:
        print(message)
    return status


def main():
    app=application()
    if sys.argv[1:2] == ["--check-pdf"]:
        sys.exit(check_pdf(app,sys.argv[2] if len(sys.argv)>2 else None))
    win=Window()
    if sys.argv[1:] == ["--check"]:
        win.close()
        sys.exit(0)
    recent=win.recents()
    path=Path(sys.argv[1]) if len(sys.argv)>1 else Path(recent[0]) if recent else SAMPLE
    if not win.project(path) and not win.project(SAMPLE):
        sys.exit(1)
    win.showNormal()
    sys.exit(app.exec())
