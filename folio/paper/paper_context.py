"""Static LaTeX manuscript index. Compiled labels take precedence over source order."""
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path
import os
import re

MAX_CHARS = 300_000
MAX_FILES = 200
MAX_FIGURES = 500
MAX_MENTIONS = 12
_GRAPHICS = (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".eps", ".svg")
_FLOATS = {"figure", "figure*", "teaserfigure", "sidewaysfigure", "sidewaysfigure*", "wrapfigure"}
_NUMBER = r"(?:[A-Za-z]\.?[0-9]{1,5}|[0-9]{1,5})(?:\.[0-9]{1,5})*"
_NUM_ITEM = rf"({_NUMBER})(?![0-9])(?:\s*\([a-z]\)|[a-z]\b)?"
_FIG = re.compile(rf"(?<![a-z0-9])(?:figures?|figs?\.?|그림|도표|피겨)[\s~]*{_NUM_ITEM}", re.I)
_MORE = re.compile(rf"\s*(,\s*(?:and\b)?|and\b|vs\.?|와|과|및|[&/–—~-])\s*{_NUM_ITEM}", re.I)
_TOKEN = re.compile(
    r"(?<!\\)\\(begin|end|input|include|includeonly|subfile|graphicspath|includegraphics|"
    r"caption|subcaption|subfloat|label|tikz|rotatebox|adjustbox|setcounter|addtocounter)"
    r"(?![a-zA-Z])(\*)?")
_REF = re.compile(
    r"(?<!\\)\\(?:[a-z]*ref\*?\s*\{([^{}]+)\}|hyperref\s*\[([^\]]+)\])", re.I)
_HIDDEN = re.compile(
    r"\\begin\s*\{(comment|verbatim\*?|Verbatim|minted|lstlisting|filecontents\*?)\}.*?"
    r"(?:\\end\s*\{\1\}|\Z)|\\verb\*?([^A-Za-z\s])[^\n]*?\2|"
    r"\\iffalse\b.*?(?:\\fi\b|\Z)|\\endinput\b.*|(?<=\\end\{document\}).+",
    re.S)
_COMMENT = re.compile(r"(?<!\\)((?:\\\\)*)%[^\n]*")
_SPACE = re.compile(r"\s*")
_DEFINITION = re.compile(
    r"\\(?:newcommand|renewcommand|providecommand|DeclareRobustCommand)\*?\s*"
    r"(?:\{\\[^{}]+\}|\\[A-Za-z@]+)\s*(?:\[[^\]]*\]\s*){0,2}(?=\{)"
    r"|\\(?:def|gdef|edef|xdef)\s*\\[^\n{]+(?=\{)")


def _requests(text):
    for match in _FIG.finditer(text):
        value = match[1].upper()
        yield value, match.start()
        end = match.end()
        while more := _MORE.match(text, end):
            next_value = more[2].upper()
            if more[1] in "-–—~" and value.isdigit() and next_value.isdigit():
                for n in range(int(value)+1, min(int(next_value), int(value)+20)):
                    yield str(n), more.start()
            yield next_value, more.start()
            value, end = next_value, more.end()


def requested(text):
    """Paper figure numbers in request order. A bare #n refers to a chat attachment."""
    return list(dict.fromkeys(n for n, _ in _requests(text)))


def _group(text, pos, opening="{", closing="}"):
    pos = _SPACE.match(text, pos).end()
    if text[pos:pos+1] != opening:
        return None, pos
    start, depth = pos + 1, 1
    pos += 1
    while pos < len(text):
        if text[pos] == "\\":
            pos += 2
            continue
        if text[pos] == opening:
            depth += 1
        elif text[pos] == closing:
            depth -= 1
            if not depth:
                return text[start:pos], pos+1
        pos += 1
    return None, start


def _redact(source):
    source = _COMMENT.sub(r"\1", source)
    return _HIDDEN.sub(lambda m: "\n" * m[0].count("\n"), source)


def _active_commands(text):
    # Keep macro definitions in the manuscript context. An \input in a
    # declaration alone must not authorize reading an additional file.
    skipped = 0
    definitions = iter(_DEFINITION.finditer(text))
    definition = next(definitions, None)
    for token in _TOKEN.finditer(text):
        while definition and definition.start() <= token.start():
            if definition.start() >= skipped:
                body, end = _group(text, definition.end())
                skipped = end if body is not None else len(text)
            definition = next(definitions, None)
        if token.start() >= skipped:
            yield token


def _literal(name):
    return bool(name and not re.search(r'[#\\*?:"<>|{}\x00-\x1f]|^/', name))


def _allowed(root, path):
    if not path.is_relative_to(root) or path.is_reserved():
        return False
    if any(p.startswith(".") for p in path.relative_to(root).parts):
        return False
    try:
        return path.resolve() == path and not any(
            (d / ".git").exists() for d in path.parents if d != root and d.is_relative_to(root))
    except (OSError, RuntimeError, ValueError):
        return False


def _mentions(figures, sources):
    labels, numbers = defaultdict(list), defaultdict(list)
    for fig in figures:
        numbers[fig["number"]].append(fig)
        for key in fig["labels"]:
            labels[key].append(fig)
    for source in sources:
        text = source["text"]
        lines = [m.start() for m in re.finditer("\n", text)]
        hits = [(pos, numbers[num]) for num, pos in _requests(text) if num in numbers]
        for match in _REF.finditer(text):
            for key in (match[1] or match[2]).split(","):
                if key.strip() in labels:
                    hits.append((match.start(), labels[key.strip()]))
        for pos, matches in sorted(hits, key=lambda h: h[0]):
            low, high = max(0,pos-500), min(len(text),pos+800)
            start = text.rfind("\n\n", low, pos)
            end = text.find("\n\n", pos, high)
            snippet = text[start+2 if start >= 0 else low:end if end >= 0 else high].strip()
            mention = dict(file=source["file"],line=bisect_right(lines,pos)+1,text=snippet)
            for fig in matches:
                found = fig["mentions"]
                if len(found)<MAX_MENTIONS and mention not in found:
                    found.append(mention)


def build(root, main, overlays, labels):
    """Follow literal .tex includes in order. Never execute TeX or enumerate siblings."""
    root = Path(root).resolve()
    sources, figures, warnings = [], [], []
    seen, graphic_dirs = set(), []
    remaining = MAX_CHARS
    figure = None
    sub = False
    parent_labels = []
    counter = 0
    only = None

    def warn(message):
        if message not in warnings and len(warnings)<30:
            warnings.append(message)

    def locate(name, file, image=False):
        name = name.strip().strip('"')
        if not _literal(name):
            return None
        extensions = _GRAPHICS if image else (".tex",)
        if Path(name).suffix.lower() in extensions:
            extensions = ("",)
        dirs = [main.parent] + (graphic_dirs if image else []) + [file.parent]
        for directory in dict.fromkeys(dirs):
            for ext in extensions:
                path = Path(os.path.normpath(directory / (name+ext)))
                if _allowed(root,path) and (path in overlays or path.is_file()):
                    return path
        return None

    def finish():
        nonlocal counter
        if figure["caption"] is None:
            return
        counter += 1
        number, page = str(counter), ""
        candidates = {tuple(labels[k]) for k in parent_labels if k in labels
                      and re.fullmatch(_NUMBER, labels[k][0])}
        if len(candidates)==1:
            number,page = candidates.pop()
            if number.isdigit():
                counter=int(number)
            figure["verified"]=True
        figure.update(number=number.upper(),page=str(page))
        if not figure["images"]:
            figure["needs_page"]=True
        if len(figures)<MAX_FIGURES:
            figures.append(figure)
        else:
            warn("그림 수 한도를 넘어 일부 그림을 생략했습니다.")

    def visit(file, depth):
        nonlocal remaining, figure, sub, parent_labels, counter, only
        if file in seen:
            return
        if depth>=24 or len(seen)>=MAX_FILES or remaining<=0:
            warn("소스 크기 또는 연결 한도를 넘어 일부 파일을 생략했습니다.")
            return
        seen.add(file)
        rel = file.relative_to(root).as_posix()
        try:
            if file in overlays:
                source = overlays[file][:remaining+1]
            else:
                with file.open(encoding="utf-8-sig") as stream:
                    source=stream.read(remaining+1)
        except (OSError, UnicodeError):
            warn(f"{rel} 소스를 읽지 못했습니다.")
            return
        if len(source)>remaining:
            warn(f"{rel} 소스 일부를 크기 한도로 생략했습니다.")
            source=source[:remaining]
        remaining -= len(source)
        text = _redact(source)
        sources.append(dict(file=rel,text=text))
        lines = [m.start() for m in re.finditer("\n",text)]
        for token in _active_commands(text):
            cmd, star = token.groups()
            option, pos = _group(text, token.end(), "[", "]")
            value, end = _group(text, pos)
            arg = (value or "").strip()
            line = bisect_right(lines,token.start())+1
            if cmd=="graphicspath":
                graphic_dirs[:] = [main.parent/d for d in re.findall(r"\{([^{}]*)\}",arg)
                                   if _literal(d)][:24]
            elif cmd=="includeonly":
                only = {s.strip().removesuffix(".tex") for s in arg.split(",")}
            elif cmd in ("input","include","subfile"):
                if cmd=="input" and value is None:
                    bare=re.match(r"[^\s{}]+",text[pos:pos+500])
                    arg=bare[0] if bare else ""
                if cmd=="include" and only is not None and arg.removesuffix(".tex") not in only:
                    continue
                target=locate(arg,file)
                if target:
                    visit(target,depth+1)
                else:
                    warn(f"{rel} {line}행의 연결 소스를 확인하지 못했습니다.")
            elif cmd in ("setcounter","addtocounter") and arg=="figure":
                count,_=_group(text,end)
                if count and re.fullmatch(r"-?\d{1,5}",count):
                    counter=int(count)+(counter if cmd=="addtocounter" else 0)
            elif cmd=="begin" and arg in _FLOATS:
                figure=dict(file=rel,line=line,caption=None,labels=[],images=[],mentions=[],
                            subcaptions=[],verified=False,needs_page=False)
                sub=False
                parent_labels=[]
            elif figure is None:
                continue
            elif cmd=="end" and arg in _FLOATS:
                finish()
                figure=None
            elif cmd in ("begin","end") and arg=="subfigure":
                sub=cmd=="begin"
            elif cmd=="caption" and not sub and not star and value is not None:
                figure["caption"]=arg
            elif cmd=="subcaption" or (cmd=="caption" and sub):
                figure["subcaptions"].append(arg)
            elif cmd=="subfloat":
                figure["subcaptions"].append(option or "")
            elif cmd=="label" and arg:
                figure["labels"].append(arg)
                if not sub and figure["caption"] is not None:
                    parent_labels.append(arg)
            elif cmd=="includegraphics":
                image=locate(arg,file,image=True)
                if image:
                    figure["images"].append(image.relative_to(root).as_posix())
                keys={part.partition("=")[0].strip() for part in (option or "").split(",")}
                if not image or star or keys-{"","width","height","totalheight","keepaspectratio","scale"}:
                    figure["needs_page"]=True
            elif (cmd in ("tikz","rotatebox","adjustbox") or
                  (cmd=="begin" and arg in ("tikzpicture","picture","axis","adjustbox"))):
                figure["needs_page"]=True

    if _allowed(root,main) and main.suffix.lower()==".tex":
        visit(main,0)
    else:
        warn("프로젝트 안에서 메인 문서를 찾지 못했습니다.")
    _mentions(figures,sources)
    return dict(sources=sources,figures=figures,warnings=warnings)
