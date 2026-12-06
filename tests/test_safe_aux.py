import unittest

from folio.preview.safe_aux import eligible


def aux(*lines):
    return "\n".join([r"\relax ", *lines, r"\gdef \@abspage@last{1}", ""]).encode()


TOC = r"\@writefile{toc}{\contentsline {section}{\numberline {1}First}{1}{}\protected@file@percent }"


class AuxTests(unittest.TestCase):
    def test_recognizes_standard_and_example(self):
        self.assertTrue(eligible(aux()))
        self.assertTrue(eligible(aux(TOC, r"\newlabel{eq:power_1}{{1.2}{1}}")))
        example = TOC.replace("{1}First", r"{\leavevmode {\color  {pine}01}}Superposition")
        self.assertTrue(eligible(aux(example).replace(b"\n", b"\r\n")))
        self.assertTrue(eligible(aux(TOC.replace("First", "서론"))))

    def test_unknown_commands_and_payloads(self):
        for line in (r"\bibdata{ref}", r"\citation{a}", r"\@input{other.aux}",
                     r"\newlabel{x}{{\input{a}}{1}}", r"\gdef \x{1}",
                     TOC.replace("First", r"^^5cinput other"),
                     TOC.replace("First", r"\input{other}"),
                     TOC.replace("First", "}{"),
                     TOC.replace("toc", "tex"), TOC + "%"):
            with self.subTest(line=line):
                self.assertFalse(eligible(aux(line)))

    def test_invalid_or_incomplete(self):
        for data in (b"", b"\\relax\n", aux() + b"\xff", aux() + b"\\relax",
                     aux(TOC.replace("First", "x" * (256 * 1024)))):
            self.assertFalse(eligible(data))
