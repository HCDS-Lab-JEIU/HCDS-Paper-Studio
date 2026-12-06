"""Resolve the paper context on demand, outside the editor's typing/render path."""
import re
import time
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QWidget,QHBoxLayout,QVBoxLayout,QCheckBox,QPushButton,QDialog,QPlainTextEdit,
    QMessageBox,QProgressDialog,QTabWidget,QLabel,QSizePolicy,
)
from folio.paper.paper_context import build, requested
from folio.paper.paper_images import render
from folio.assistant.chat_images import view_image,MAX_FILES


def brief(fig):
    return {k:fig[k] for k in ("number","file","line","labels","verified")}


def trim(sources,warnings,limit=140000):
    total=sum(len(s["text"]) for s in sources)
    if total<=limit:
        return sources
    warnings.append("원고가 길어 각 파일의 앞뒤를 나누어 보냅니다. 지정한 그림의 설명과 언급은 별도입니다.")
    result=[]
    for s in sources:
        text=s["text"]
        n=len(text)*limit//total//2
        if n:
            result.append(dict(file=s["file"],text=text[:n],
                               tail_start_line=text.count("\n",0,len(text)-n)+1,tail=text[-n:]))
    return result


class PaperBar(QWidget):
    def __init__(self,panel):
        super().__init__(panel)
        self.panel=panel
        self.preview=None
        self.permission=None
        row=QHBoxLayout(self)
        row.setContentsMargins(0,0,0,0)
        self.whole=QCheckBox("논문 전체 참고")
        self.whole.setChecked(True)
        self.whole.setToolTip("메인 문서에 연결된 소스를 읽고, 지목한 논문 그림을 함께 보냅니다.")
        row.addWidget(self.whole)
        row.addStretch()
        self.details=QPushButton("자료 확인")
        self.details.setObjectName("accent")
        self.details.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
        self.details.clicked.connect(self.inspect)
        row.addWidget(self.details)
        panel.compose.textChanged.connect(self.refresh)
        panel.tray.changed.connect(self.refresh)
        self.whole.toggled.connect(self.refresh)
        self.hide()

    def bind(self,preview):
        self.preview=preview
        self.show()
        self.refresh()

    def active(self):
        return self.preview is not None and self.whole.isChecked()

    def targets(self):
        """Explicit manuscript numbers take precedence over deictic follow-ups."""
        if not self.active():
            return []
        text=self.panel.compose.toPlainText()
        nums=requested(text)
        if nums:
            return [dict(number=n) for n in nums]
        if (not self.panel.tray.images and not re.search(r"#\s*\d",text)
                and re.search(r"(?:이|그|앞의|위의|이전|해당)\s*(?:그림|도표|캡션)|"
                              r"(?:this|that|previous)\s+(?:figure|caption)|캡션|caption",text,re.I)):
            for row in reversed(self.panel.threads.rows):
                figs=row.get("paper",{}).get("figures")
                if figs:
                    return figs
                if row.get("images") or row.get("recalled"):
                    break
        return []

    def refresh(self):
        targets=self.targets()
        self.details.setVisible(self.active())
        label=", ".join(f["number"] for f in targets[:2])
        if len(targets)>2:
            label+="…"
        self.details.setText("Fig. "+label+" · 자료 확인" if targets else "자료 확인")
        self.panel.recall.refresh()
        self.panel.scope.setText(self.panel.scope_text())

    def wait_for_pdf(self):
        prev=self.preview
        if prev._pdf or prev._log:
            return
        dialog=QProgressDialog("최신 PDF에서 그림 번호를 확인하고 있습니다…","취소",0,0,self)
        dialog.setWindowTitle("논문 그림 확인")
        timer=QTimer(dialog)
        start=time.monotonic()
        timer.timeout.connect(lambda:dialog.accept() if prev._pdf or prev._log or
                              time.monotonic()-start>310 else None)
        timer.start(100)
        ok=dialog.exec()
        timer.stop()
        dialog.deleteLater()
        if not ok:
            raise InterruptedError()

    def prepare(self):
        prev=self.preview
        targets=self.targets()
        if len(targets)+len(self.panel.tray.images)>MAX_FILES:
            raise ValueError("논문 그림과 새 첨부를 합쳐 4장까지 요청할 수 있습니다.")
        if targets:
            self.wait_for_pdf()
        if not prev._source or prev._source[0]!=self.panel.threads.root:
            raise ValueError("현재 논문의 메인 문서를 확인해 주세요.")
        root,main,overlays=prev._source
        index=build(root,main,overlays,prev.labels)
        figures=[]
        images=[]
        warnings=list(index["warnings"])
        for target in targets:
            n=target["number"]
            # If a follow-up has stable labels, resolve those instead of blindly
            # reusing a number that may have moved after a manuscript edit.
            labels=set(target.get("labels",[]))
            matches=[f for f in index["figures"] if (labels.intersection(f["labels"])
                     if labels else f["number"]==n)]
            if len(matches)!=1:
                raise ValueError(f"Figure {n}을 한 개로 특정하지 못했습니다. 메인 문서와 그림 번호를 확인하세요.")
            fig=matches[0]
            if not fig["verified"]:
                warnings.append(f'Figure {n} 번호는 소스 순서로 추정했습니다. '
                                f'{fig["file"]}:{fig["line"]} · {fig["caption"][:120]}')
            if n!=fig["number"]:
                warnings.append(f'기존 Figure {n}의 현재 번호는 {fig["number"]}입니다.')
            image=render(root,fig,prev.doc if prev._pdf else None)
            if image["kind"]=="page":
                warnings.append(f'Figure {fig["number"]}이 있는 PDF {fig["page"]}쪽 전체를 보냅니다.')
            images.append(image)
            figures.append(fig)
        sources=trim(index["sources"],warnings)
        paper=dict(main=main.relative_to(root).as_posix(),sources=sources,figures=figures,
                   figure_index=[dict(brief(f),caption=f["caption"][:300]) for f in index["figures"]],
                   warnings=warnings)
        metadata=dict(files=[s["file"] for s in sources],figures=[brief(f) for f in figures])
        return paper,images,metadata

    def confirm(self,paper,metadata):
        identity=(self.panel.threads.root,paper["main"],tuple(metadata["files"]))
        if identity==self.permission and not paper["warnings"]:
            return True
        lines=[f'메인 문서 {paper["main"]} · 소스 {len(metadata["files"])}개',
               ", ".join(metadata["files"])[:420],
               "현재 파일 또는 선택 영역과 함께, 연결된 원고와 저장 전 수정도 Codex로 전송합니다. "
               "그림을 지목하면 이미지, 캡션과 본문 언급을 함께 보냅니다.",
               "최근 대화와 제안, 입력창에 표시된 새 첨부와 이전 그림도 보냅니다. "
               "계정 사용량이 소모됩니다. 대화와 직접 첨부한 그림은 이 PC에 암호화 없이 저장합니다.",
               "수정 제안은 현재 파일이나 선택 영역에만 적용합니다."]
        for f in paper["figures"]:
            lines.append(f'Figure {f["number"]} · {f["file"]}:{f["line"]} · {f["caption"][:130]}')
        lines.extend(paper["warnings"][:8])
        lines.append("전송을 허용할까요? 범위를 줄이려면 ‘논문 전체 참고’를 끄세요.")
        dialog=QMessageBox(QMessageBox.Question,"논문 자료 전송", "\n\n".join(lines),
                           QMessageBox.Yes|QMessageBox.No,self)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setDefaultButton(QMessageBox.No)
        if dialog.exec()!=QMessageBox.Yes:
            return False
        self.permission=identity
        return True

    def inspect(self):
        try:
            paper,images,_=self.prepare()
        except InterruptedError:
            return
        except (OSError,ValueError) as e:
            QMessageBox.warning(self,"논문 자료",str(e))
            return
        dialog=QDialog(self)
        dialog.setWindowTitle("질문과 함께 보낼 논문 자료")
        dialog.resize(720,600)
        box=QVBoxLayout(dialog)
        tabs=QTabWidget()
        box.addWidget(tabs)
        for f,image in zip(paper["figures"],images):
            page=QWidget()
            column=QVBoxLayout(page)
            title="Figure "+f["number"]
            preview=QLabel()
            pixmap=QPixmap()
            pixmap.loadFromData(image["data"])
            preview.setPixmap(pixmap.scaled(640,230,Qt.KeepAspectRatio,Qt.SmoothTransformation))
            preview.setAlignment(Qt.AlignCenter)
            column.addWidget(preview)
            zoom=QPushButton("그림 확대")
            zoom.clicked.connect(lambda _,im=image:view_image(dialog,im))
            column.addWidget(zoom)
            status="PDF 번호 확인" if f["verified"] else "소스 순서 추정"
            lines=[f'{title} · {status} · {f["file"]}:{f["line"]}',image["name"],
                   f["caption"],", ".join(f["images"]),"본문 언급"]
            lines.extend(f'{m["file"]}:{m["line"]}\n{m["text"]}' for m in f["mentions"])
            if not f["mentions"]:
                lines.append("직접적인 언급을 찾지 못했습니다.")
            column.addWidget(QPlainTextEdit("\n\n".join(lines),readOnly=True))
            tabs.addTab(page,title)
        content=list(paper["warnings"])
        for s in paper["sources"]:
            content.extend(["──── "+s["file"],s["text"]])
            if "tail" in s:
                content.extend(["…",s["tail"]])
        tabs.addTab(QPlainTextEdit("\n\n".join(content),readOnly=True),f'소스 {len(paper["sources"])}개')
        dialog.exec()
        dialog.deleteLater()
