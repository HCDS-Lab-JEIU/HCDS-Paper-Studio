"""Read Tectonic's SyncTeX v1 horizontal boxes in PDF points (top origin)."""
import gzip
import hashlib
import io
import json
import re
import zlib
from typing import NamedTuple


class Document(bytes):
    sync = b""


def digest(source):
    return hashlib.sha256(source.replace("\r\n","\n").replace("\xa0"," ").encode()).hexdigest()


def unpack(data):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        raw=stream.read(64*1024**2+1)
    if len(raw)>64*1024**2:
        raise ValueError("SyncTeX too large")
    return raw.decode("utf-8",errors="replace")


def attach(result,src,relative,originals):
    data,log=result
    if not getattr(data,"sync",None):
        return result
    try:
        files={}
        for tag,name in re.findall(r"^Input:(\d+):([^\r\n]+)",unpack(data.sync),re.M):
            path=(src/relative.parent/name).resolve()
            if path.suffix.lower()!=".tex" or not path.is_relative_to(src):
                continue
            rel=path.relative_to(src)
            source=originals.get(rel)
            if source is None:
                source=path.read_text(encoding="utf-8-sig")
            files[tag]=[str(rel),digest(source)]
        data.sync=hashlib.sha256(data).digest()+json.dumps(files).encode()+b"\n"+data.sync
    except (OSError,ValueError,EOFError,zlib.error):
        data.sync=b""
    return data,log


class Box(NamedTuple):
    file: str
    line: int
    page: int
    left: float
    top: float
    right: float
    bottom: float


def boxes(raw,files):
    unit,mag,dx,dy=1,1000,0,0
    stack=[]
    page=-1
    for row in raw.splitlines():
        if not row:
            continue
        kind=row[0]
        if row.startswith("Unit:"): unit=int(row[5:])
        elif row.startswith("Magnification:"): mag=int(row[14:])
        elif row.startswith("X Offset:"): dx=int(row[9:])
        elif row.startswith("Y Offset:"): dy=int(row[9:])
        elif kind=="{":
            page=int(row[1:])-1
            scale=unit*mag/1000/65781.76
            stack.clear()
        elif kind==")" and stack:
            box,points,children=stack.pop()
            if stack:
                stack[-1][2].append(box)
            if box.bottom<=box.top or box.right<=box.left:
                continue
            # Trailing glue/kern often points at a blank line or \end{document}.
            # The preceding word belongs to the last real content node.
            right=box.right
            runs=[]
            for typ,file,line,x,w in points:
                if typ=="k" and w>2 and abs(x-box.right)<1:
                    right=min(right,x-w)
                if not file or typ=="k" or (typ=="g" and x>=box.right-.1):
                    continue
                if runs and runs[-1][:2]==(file,line):
                    runs[-1]=(file,line,max(x,runs[-1][2]))
                else:
                    runs.append((file,line,x))
            if not runs and not children and box.file:
                runs=[(box.file,box.line,right)]
            left=box.left
            for n,(file,line,x) in enumerate(runs):
                end=max(left,min(right,x) if n+1<len(runs) else right)
                if end>left and line>0:
                    yield Box(file,line,page,left,box.top,end,box.bottom)
                left=end
        elif page>=0 and kind in "(gx$kh":
            parts=row[1:].split(":")
            if len(parts)<2:
                continue
            tag,line,*_=parts[0].split(",")
            file=files.get(tag,("",))[0]
            x,y=map(int,parts[1].split(","))
            x,y=(x+dx)*scale,(y+dy)*scale
            dims=[int(v)*scale for v in parts[2].split(",")] if len(parts)>2 else [0]
            if kind=="(":
                w,h,d=dims
                stack.append((Box(file,int(line),page,x,y-h,x+w,y+d),[],[]))
            elif stack:
                stack[-1][1].append((kind,file,int(line),x,dims[0]))


def read(data,pages):
    blob=getattr(data,"sync",b"")
    if blob and blob[:32]==hashlib.sha256(data).digest():
        try:
            header,raw=blob[32:].split(b"\n",1)
            files=json.loads(header)
            return dict(files.values()),[b for b in boxes(unpack(raw),files) if 0<=b.page<pages]
        except (OSError,ValueError,EOFError,zlib.error,TypeError,KeyError,IndexError,AttributeError,OverflowError):
            pass
    return {},[]


MATH=re.compile(r"\\\[.*?\\\]|\$\$.*?\$\$|\\begin\{((?:equation|align|gather|multline|displaymath|eqnarray|alignat|flalign)\*?)\}.*?\\end\{\1\}",re.S)


def math_rows(source,a,b,group):
    """AMS may assign every row to the closing line. Split only unambiguous rows."""
    lines=source.split("\n")
    starts=[]
    new=True
    for i in range(a,b+1):
        content=re.sub(r"\\(?:begin|end|label)\{[^}]*\}|\\\[|\\\]|\$\$|%.*","",lines[i-1]).strip()
        if content and new:
            starts.append(i)
            new=False
        if r"\\" in content:
            new=True
    if len(starts)==1:
        return {r:starts[0] for r in group if r.line in (a,b)}
    rows=[]
    for r in sorted(group,key=lambda r:(r.page,r.top)):
        if not rows or r.page!=rows[-1][0].page or r.top>=bottom:
            rows.append([])
            bottom=r.bottom
        bottom=max(bottom,r.bottom)
        rows[-1].append(r)
    if len(rows)==len(starts):
        return {r:line for line,row in zip(starts,rows) for r in row}
    return {}


def span(source,line):
    lines=source.split("\n")
    for m in MATH.finditer(source):
        a=source.count("\n",0,m.start())+1
        b=a+m[0].count("\n")
        if a<=line<=b:
            return a,b,True
    def boundary(s):
        return not s.strip() or re.match(r"\s*\\(?:begin|end|par\b|\[|\]|(?:sub)*section)",s)
    a=b=line
    if not boundary(lines[line-1]):
        while a>1 and not boundary(lines[a-2]): a-=1
        while b<len(lines) and not boundary(lines[b]): b+=1
    return a,b,False
