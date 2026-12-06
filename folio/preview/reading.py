"""Display-only PDF selections, stored in page coordinates."""
import re
from contextlib import closing, contextmanager
from difflib import SequenceMatcher

import pypdfium2 as pdf
from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QPainter, QColor, QCursor
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import QToolTip
from folio.preview.inverse import normalized
from folio.preview import syncmap


def paragraph(source, pos):
    start,end=0,len(source)
    for m in re.finditer(r"\n[ \t]*\n|\\par\b|\\(?:begin|end)\{[^}]*\}",source):
        if m.end()<=pos:
            start=m.end()
        elif m.start()>=pos:
            end=m.start()
            break
    prose=re.sub(r"(?<!\\)%[^\n]*|\\(?:label|cite\w*|ref)\{[^}]*\}|\\[a-zA-Z]+\*?",
                 lambda m:" "*len(m[0]),source[start:end])
    return normalized(prose),len(normalized(prose[:pos-start]))


def match(body, query, pivot):
    if not query:
        return
    pivot=min(pivot,len(query)-1)
    at=body.find(query)
    if at>=0:
        if body.find(query,at+1)<0:
            return at,at+pivot,at+len(query)-1
        return
    # Bound fuzzy matching for documents with no paragraph separators.
    cut=max(0,pivot-1500)
    query=query[cut:pivot+1500]
    pivot-=cut
    # Anchor near the click, then bridge small changes such as citation numbers.
    for i in sorted(range(max(0,pivot-80),min(len(query)-11,pivot+80)),key=lambda i:abs(i-pivot+6)):
        seed=query[i:i+12]
        at=body.find(seed)
        if at<0 or body.find(seed,at+1)>=0:
            continue
        lo=max(0,at-i-60)
        window=body[lo:at-i+len(query)+60]
        blocks=SequenceMatcher(None,query,window,autojunk=False).get_matching_blocks()
        blocks=[b for b in blocks if b.size>=5 and abs(lo+b.b-b.a-at+i)<=60]
        if blocks:
            b=min(blocks,key=lambda b:max(b.a-pivot,pivot-b.a-b.size+1,0))
            target=lo+b.b+max(0,min(b.size-1,pivot-b.a))
            return lo+blocks[0].b,target,lo+blocks[-1].b+blocks[-1].size-1


class ReadingView(QPdfView):
    def __init__(self, preview):
        super().__init__(preview)
        self.preview=preview
        self.pdf=None
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.clear)
        self.invalidate()

    def clear(self):
        self.timer.stop()
        self.anchor=None
        self.marks={}
        self.viewport().update()

    def invalidate(self):
        self.clear()
        self.set_sync(b"")
        if self.pdf is not None:
            self.pdf.close()
        self.pdf=None
        self.words={}
        self.index=None

    def set_sync(self,data):
        self.sync_data=data if getattr(data,"sync",None) else b""
        self.mapping=None

    def sync(self):
        if self.mapping is None:
            self.mapping=syncmap.read(self.sync_data,self.document().pageCount())
        return self.mapping

    def synced_box(self,point):
        for i,x,y,s,h in self.pages():
            if s<=0 or not y<=point.y()<y+s*h:
                continue
            px,py=(point.x()-x)/s,(point.y()-y)/s
            def score(b):
                return (max(b.left-px,px-b.right,0)**2+max(b.top-py,py-b.bottom,0)**2,
                        (b.bottom-b.top)*(b.right-b.left))
            box=min((b for b in self.sync()[1] if b.page==i),key=score,default=None)
            if box and score(box)[0]<=16:
                return box

    def center(self,page,l,top):
        _,x,y,s,h=next(row for row in self.pages() if row[0]==page)
        for bar,delta in ((self.verticalScrollBar(),y+top*s-self.viewport().height()/2),
                          (self.horizontalScrollBar(),x+l*s-self.viewport().width()/2)):
            bar.setValue(bar.value()+round(delta))
        self.viewport().update()
        self.timer.start(2200)

    def columns(self,targets,line):
        """Align a whole source line only when the glyphs agree inside its boxes."""
        plain=re.sub(r"\\[a-zA-Z]+\*?|(?<!\\)%.*",lambda m:" "*len(m[0]),line)
        source=[(letter,j) for j,c in enumerate(plain) for letter in normalized(c)]
        if not source:
            return []
        glyphs=[]
        for i in sorted({r.page for r in targets}):
            rows=[r for r in targets if r.page==i]
            height=self.document().pagePointSize(i).height()
            with self.page(i) as text:
                for j,c in enumerate(self.words[i]):
                    chars=normalized(c)
                    if not chars:
                        continue
                    l,b,r,t=text.get_charbox(j)
                    x,y=(l+r)/2,height-(b+t)/2
                    if any(q.left-.5<=x<=q.right+.5 and q.top-1<=y<=q.bottom+1 for q in rows):
                        glyphs.extend((letter,(i,j),x,y) for letter in chars)
        if [g[0] for g in glyphs]==[s[0] for s in source]:
            return [(s[1],*g[1:]) for s,g in zip(source,glyphs)]
        return []

    def sync_forward(self,file,source,pos):
        hashes,boxes=self.sync()
        if hashes.get(file)!=syncmap.digest(source):
            return False
        line=source.count("\n",0,pos)+1
        a,b,math=syncmap.span(source,line)
        group=[r for r in boxes if r.file==file and a<=r.line<=b]
        if not group:
            return False
        if math:
            rows=syncmap.math_rows(source,a,b,group)
            group=[r._replace(line=rows.get(r,r.line)) for r in group]
        closest=min(group,key=lambda r:abs(r.line-line)).line
        targets=[r for r in group if r.line==closest]
        target=max(targets,key=lambda r:r.right-r.left)
        x=(target.left+target.right)/2
        if not math:
            # SyncTeX has no columns. Estimate the wrapped row by its printed width.
            offset=source.rfind("\n",0,pos)+1
            fraction=(pos-offset)/max(1,len(source.split("\n")[line-1]))
            distance=fraction*sum(r.right-r.left for r in targets)
            for target in targets:
                x=min(target.right,target.left+distance)
                distance-=target.right-target.left
                if distance<=0:
                    break
        self.clear()
        for r in (targets if math and rows else group):
            h=self.document().pagePointSize(r.page).height()
            self.marks.setdefault(r.page,[]).append((r.left,h-r.bottom,r.right,h-r.top))
        columns=self.columns(targets,source.split("\n")[line-1]) if not math and closest==line else []
        if columns:
            _,(page,_),x,y=min(columns,key=lambda c:abs(c[0]-(pos-offset)))
            self.center(page,x,y)
        else:
            self.center(target.page,x,target.top)
        return True

    @contextmanager
    def page(self,i):
        if self.pdf is None:
            self.pdf=pdf.PdfDocument(bytes(self.preview.buffer.data()))
        with closing(self.pdf[i]) as page, closing(page.get_textpage()) as text:
            if i not in self.words:
                # Keep PDFium character indices even for non-printing characters.
                self.words[i]="".join(chr(pdf.raw.FPDFText_GetUnicode(text,j) or 32)
                                      for j in range(text.count_chars()))
            yield text

    def pages(self):
        m=self.documentMargins()
        width=self.viewport().width()
        bar=self.horizontalScrollBar()
        y=m.top()-self.verticalScrollBar().value()
        for i in range(self.document().pageCount()):
            size=self.document().pagePointSize(i)
            s=((width-m.left()-m.right())/size.width() if self.zoomMode()==self.ZoomMode.FitToWidth
               else self.zoomFactor()*self.logicalDpiX()/72)
            x=(width+bar.maximum()-round(size.width()*s))/2-bar.value()
            yield i,x,y,s,size.height()
            y+=int(size.height()*s+.5)+self.pageSpacing()

    def hit(self,point):
        for i,x,y,s,h in self.pages():
            if s>0 and y<=point.y()<y+s*h:
                with self.page(i) as text:
                    j=text.get_index((point.x()-x)/s,h-(point.y()-y)/s,4,4)
                    if j is not None and j>=0:
                        return i,j

    def select(self,a,b):
        (first,start),(last,end)=sorted((a,b))
        self.marks={}
        for i in range(first,last+1):
            with self.page(i) as text:
                l=start if i==first else 0
                r=end+1 if i==last else text.count_chars()
                if r>l:
                    self.marks[i]=[text.get_rect(k) for k in range(text.count_rects(l,r-l))]
        self.viewport().update()

    def paintEvent(self,event):
        super().paintEvent(event)
        if not self.marks:
            return
        painter=QPainter(self.viewport())
        painter.setCompositionMode(QPainter.CompositionMode_Multiply)
        for i,x,y,s,h in self.pages():
            for l,b,r,t in self.marks.get(i,()):
                painter.fillRect(QRectF(x+l*s,y+(h-t-1)*s,(r-l)*s,(t-b+2)*s),
                                 QColor(255,224,60,170))
        painter.end()

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.clear()
            self.anchor=self.hit(event.position())
            if self.anchor:
                self.setFocus()
                i,j=self.anchor
                word=self.words[i]
                a=b=j
                if word[j].isalnum():
                    while a and word[a-1].isalnum():
                        a-=1
                    while b+1<len(word) and word[b+1].isalnum():
                        b+=1
                self.select((i,a),(i,b))
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self.anchor and event.buttons() & Qt.LeftButton:
            hit=self.hit(event.position())
            if hit and hit!=self.anchor:
                self.select(self.anchor,hit)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if self.anchor and event.button()==Qt.LeftButton:
            end=self.hit(event.position())
            if end and end!=self.anchor:
                self.select(self.anchor,end)
            self.anchor=None
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self,event):
        if event.button()!=Qt.LeftButton:
            return super().mouseDoubleClickEvent(event)
        self.clear()
        hit=self.hit(event.position())
        box=self.synced_box(event.position())
        before=after=""
        if hit:
            i,j=hit
            before,after=self.words[i][max(0,j-120):j],self.words[i][j:j+120]
        if box:
            self.preview.syncJump.emit((box,hit),before,after)
        elif hit:
            self.preview.jump.emit(before,after)
        else:
            self.preview.jump_failed()

    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Escape:
            self.clear()
        else:
            super().keyPressEvent(event)

    def forward(self,source,pos):
        self.clear()
        if self.index is None:
            letters,offsets=[],[]
            for i in range(self.document().pageCount()):
                with self.page(i):
                    for j,c in enumerate(self.words[i]):
                        chars=normalized(c)
                        letters.append(chars)
                        offsets.extend([(i,j)]*len(chars))
            self.index="".join(letters),offsets
        body,offsets=self.index
        result=match(body,*paragraph(source,pos))
        if not result:
            QToolTip.showText(QCursor.pos(),"PDF에서 문단을 찾지 못했습니다. 갱신 후 본문을 다시 선택하세요.",self)
            return
        start,(page,j),end=[offsets[k] for k in result]
        self.select(start,end)
        with self.page(page) as text:
            l,b,r,t=text.get_charbox(j)
        self.center(page,l,self.document().pagePointSize(page).height()-t)
