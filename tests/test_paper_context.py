import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from folio.paper.paper_context import build, requested


class PaperContextTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()/"paper"
        self.root.mkdir()
        self.main=self.root/"main.tex"

    def write(self,name,content):
        path=self.root/name
        path.parent.mkdir(exist_ok=True,parents=True)
        path.write_text(content,encoding="utf-8")
        return path

    def test_question_syntax(self):
        self.assertEqual(requested("Figure 3(a), Fig. 5b, 그림7, #1, 이미지 4"),["3","5","7"])
        self.assertEqual(requested("Figures 2–4 and 7. Fig. 4.3과 6. 그림 A.1"),["2","3","4","7","4.3","6","A.1"])
        self.assertEqual(requested("첫 번째 그림, #3, image 3"),[])

    def test_nested_overlays_subcaptions_and_cross_file_mentions(self):
        self.write("main.tex",r"""\graphicspath{{images/}}
\input{start}
\include{chapter}
\begin{figure}\caption{Last}\end{figure}
\end{document}""")
        self.write("images/drawing.pdf","")
        self.write("images/b.png","")
        self.write("start.tex",r"""% private
Before \cref{table,fig:some space}.
\begin{figure}\caption{First}\end{figure}""")
        self.write("chapter.tex",r"\subfile{plot}")
        plot=self.write("plot.tex","Original")
        revised=r"""\begin{figure*}
\begin{subfigure}{.4\linewidth}
\includegraphics[width=\linewidth]{drawing}
\caption{Sub A}\label{sub-a}
\end{subfigure}
\includegraphics{images/b.png}
\caption[Short]{Value \textbf{of {x}} at 5\%.}
\label{fig:some space}
\end{figure*}

This is Figure 9. See \subref{sub-a}."""
        src=build(self.root,self.main,{plot:revised},{"fig:some space":("9","12"),"sub-a":("9a","12")})
        self.assertFalse(src["warnings"])
        self.assertEqual([s["file"] for s in src["sources"]],["main.tex","start.tex","chapter.tex","plot.tex"])
        self.assertEqual([f["number"] for f in src["figures"]],["1","9","10"])
        fig=src["figures"][1]
        self.assertTrue(fig["verified"])
        self.assertFalse(fig["needs_page"])
        self.assertEqual(fig["page"],"12")
        self.assertEqual(fig["caption"],r"Value \textbf{of {x}} at 5\%.")
        self.assertEqual(fig["subcaptions"],["Sub A"])
        self.assertEqual(fig["images"],["images/drawing.pdf","images/b.png"])
        self.assertEqual([(m["file"],m["line"]) for m in fig["mentions"]],[("start.tex",2),("plot.tex",11)])
        self.assertEqual(plot.read_text(),"Original")

    def test_exclude_comments_unlinked_external_and_inactive_sources(self):
        for name in ("../outside.tex","draft.tex","secret.tex",".private/hidden.tex","included.tex"):
            self.write(name,"Hidden text")
        self.write("main.tex",r"""% \input{secret}
\begin{comment}\input{secret}\end{comment}
\iffalse\input{secret}\fi
\input{../outside}
\input{.private/hidden}
\includeonly{other}
\include{included}
\input{main}
\begin{figure}\caption{Test}\end{figure}
\newcommand{\old}{\input{draft}}
\end{document}
\input{draft}
""")
        result=build(self.root,self.main,{}, {})
        self.assertEqual(len(result["sources"]),1)
        self.assertTrue(result["warnings"])
        self.assertNotIn("secret",result["sources"][0]["text"])
        self.assertEqual(result["figures"][0]["line"],9)

    def test_rendered_page_required(self):
        self.write("parts/a.png","")
        self.write("parts/b.tex",r"\includegraphics[width=1in,trim=0 1 0 1,clip]{a.png}")
        self.write("main.tex",r"""\begin{figure}
\input{parts/b}
\caption{Cropped}\end{figure}
\begin{figure}\begin{tikzpicture}\end{tikzpicture}\caption{Graphic}\end{figure}
\begin{figure}\includegraphics{\filename}\caption{Computed}\end{figure}""")
        figs=build(self.root,self.main,{}, {})["figures"]
        self.assertEqual(len(figs),3)
        self.assertEqual(figs[0]["images"],["parts/a.png"])
        self.assertTrue(all(f["needs_page"] and not f["verified"] for f in figs))

    def test_size_warning(self):
        self.write("main.tex",r"\input{chapter}")
        self.write("chapter.tex","test"*100)
        with patch("folio.paper.paper_context.MAX_CHARS",50):
            ctx=build(self.root,self.main,{}, {})
        self.assertTrue(ctx["warnings"])
        self.assertLessEqual(sum(len(s["text"]) for s in ctx["sources"]),50)
