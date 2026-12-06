r"""Incremental BibTeX for conventional acmart documents in a private preview tree.

Tectonic runs BibTeX and another TeX pass whenever it sees \bibdata. When
the database and citation inputs match a previous run, let LaTeX read the
same .bbl but emit a no-op marker instead. Keep automatic TeX reruns and
check the actual emitted BibTeX records before accepting the result.
These compiler outputs are TeX code. Only use with trusted projects.
"""
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
import re


_BIB = re.compile(rb"(?m)^[ \t]*\\bibliography\{([\w-]+)\}[ \t]*\r?$")
_ACM = re.compile(rb"(?m)^\\documentclass(?:\[[^]\r\n]*\])?\{acmart\}")
_PATCH = (br"\makeatletter\patchcmd{\bibliography}{\string\bibdata}"
          br"{\string\@gobble}{}{\errmessage{Cannot reuse bibliography}}\makeatother")
_RECORD = re.compile(rb"(?m)^\\(?:citation|bibstyle|bibdata|bibcite|@input|@gobble)\{.*$")
_CONTROL = re.compile(rb"\\[a-zA-Z@]+")
_KEYS = re.compile(rb"\\(?:[a-zA-Z]*cite[a-zA-Z]*|[a-zA-Z]*ref|label|include|input|bibliographystyle)"
                   rb"\*?(?:\s*\[[^\]]*\])*\s*\{[^}]*\}", re.I)


def _context(src, relative, main):
    preamble, begin, _ = main.partition(br"\begin{document}")
    bibs = list(_BIB.finditer(main))
    if not begin or not _ACM.search(preamble) or len(bibs) != 1:
        return None
    match = bibs[0]
    db = match[1]
    if not (src / relative.parent / (db.decode("ascii") + ".bib")).is_file():
        return None
    # The cheap source check catches literal citation changes before running
    # TeX. It does not replace the post-compile check (e.g. macro arguments).
    fingerprints = {}
    for file in src.rglob("*"):
        ext = file.suffix.lower()
        if ext in (".aux", ".out", ".bbl", ".toc", ".lof", ".lot"):
            return None  # never shadow project-supplied intermediates
        if ext == ".tex":
            content = file.read_bytes()
            if any(s in content for s in (br"\includeonly", br"\nofiles", b"biblatex", br"\@gobble")):
                return None
            fingerprints[file] = (_CONTROL.findall(content), _KEYS.findall(content))
        elif ext in (".bib", ".bst", ".sty", ".cls", ".cfg", ".def"):
            fingerprints[file] = sha256(file.read_bytes()).digest()
    return (relative, preamble, db, fingerprints), match.start()


def _records(files):
    return {p: _RECORD.findall(data) for p, data in files.items() if p.suffix == ".aux"}


def _seed(files, name, db):
    aux, bbl = name.with_suffix(".aux"), name.with_suffix(".bbl")
    record = br"\bibdata{" + db + b"}"
    if not files.get(bbl) or aux not in files or record not in files[aux].splitlines():
        return None
    lines = [line.rstrip(b"\r") for rows in _records(files).values() for line in rows]
    if (sum(line.startswith(br"\bibdata") for line in lines) != 1
            or sum(line.startswith(br"\bibstyle") for line in lines) != 1
            or any(line.startswith(br"\@gobble") for line in lines)
            or not any(line.startswith(br"\bibcite") for line in lines)
            or any(p.suffix == ".bbl" and p != bbl for p in files)):
        return None
    for line in lines:
        if line.startswith(br"\@input"):
            child = re.fullmatch(rb"\\@input\{([\w./-]+\.aux)\}", line)
            if not child or Path(child[1].decode("ascii")) not in files:
                return None
    result = dict(files)
    result[aux] = files[aux].replace(record, br"\@gobble{" + db + b"}", 1)
    return result


class ReferenceCache:
    def __init__(self):
        self.key = self.files = None

    def render(self, src, relative, exe, cancel, render):
        tex = src / relative
        original = tex.read_bytes()
        context = _context(src, relative, original)
        if not context:
            return None
        key, pos = context
        seed = self.files if self.key == key else None
        # Commit cache changes only after success. Transient syntax errors
        # during typing must not evict the previous, fully checked state.
        if seed:
            fresh = {}
            try:
                with ExitStack() as cleanup:
                    for rel, data in seed.items():
                        target = tex.parent / rel
                        if rel.anchor or ".." in rel.parts or target.resolve() != target:
                            raise RuntimeError("Unsafe intermediate path")
                        with target.open("xb") as out:
                            cleanup.callback(target.unlink, missing_ok=True)
                            out.write(data)
                    cleanup.callback(tex.write_bytes, original)
                    tex.write_bytes(original[:pos] + _PATCH + original[pos:])
                    pdf, log, _ = render(exe, tex, cancel, keep=True, collect=fresh)
                bbl = Path(tex.name).with_suffix(".bbl")
                if (fresh.keys() == seed.keys() - {bbl}
                        and _records(seed) == _records(fresh)):
                    fresh[bbl] = seed[bbl]
                    self.key, self.files = key, fresh
                    return pdf, log
            except RuntimeError:
                if cancel.is_set():
                    raise
            # Unknown output or changed effective citations: discard the
            # provisional result, including any PDF, and run normal BibTeX.
        files = {}
        pdf, log, _ = render(exe, tex, cancel, keep=True, collect=files)
        self.key, self.files = key, _seed(files, Path(tex.name), key[2])
        return pdf, log
