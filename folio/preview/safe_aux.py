"""Recognize a small subset of .aux for interactive reuse in trusted projects.

An .aux file is TeX source. Unknown formats must fall back to a fresh build.
This recognizer assumes standard catcodes and macros; it is not a sandbox.
"""
import re


_PAGE = r"[0-9]{1,8}"
_NUMBER = r"[0-9]{1,8}(?:\.[0-9]{1,8}){0,6}"
# xcolor expands a colored section number this way in the example.
_NUMBER = rf"(?:{_NUMBER}|\\leavevmode \{{\\color  \{{[A-Za-z]+\}}{_NUMBER}\}})"
_TITLE = r"[A-Za-z0-9가-힣 ,.:()'/-]*"
_TOC = re.compile(
    r"\\@writefile\{toc\}\{\\contentsline \{(?:part|chapter|section|subsection|subsubsection)\}"
    + r"\{\\numberline \{" + _NUMBER + r"\}" + _TITLE + r"\}"
    + r"\{" + _PAGE + r"\}\{\}\\protected@file@percent \}"
)
_LABEL = re.compile(
    r"\\newlabel\{[A-Za-z0-9:._-]+\}\{\{" + _NUMBER + r"\}\{" + _PAGE + r"\}\}"
)
_LAST = re.compile(r"\\gdef \\@abspage@last\{" + _PAGE + r"\}")


def eligible(aux: bytes) -> bool:
    if not aux or len(aux) > 256 * 1024:
        return False
    try:
        lines = aux.decode("utf-8").replace("\r\n", "\n").removesuffix("\n").split("\n")
    except UnicodeDecodeError:
        return False
    if lines[0].rstrip(" ") != r"\relax" or not _LAST.fullmatch(lines[-1]):
        return False
    return all(_TOC.fullmatch(line) or _LABEL.fullmatch(line) for line in lines[1:-1])
