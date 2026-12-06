"""Measure preview request through Qt PDF load and first-page rasterization."""
import importlib
import sys
import time
import statistics
from folio import ROOT
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSize

def measure(module):
    target=importlib.import_module("folio.preview.preview" if module=="preview" else module)
    app=QApplication.instance() or QApplication([])
    root=ROOT / 'The Geometry of Sound'
    main=root/'main.tex'
    content=main.read_text('utf-8')
    panel=target.Preview()
    elapsed=[]
    try:
        for n in range(6):
            start=time.perf_counter()
            panel.update_source(root,main,{main:content.replace('440 and 444',f'{440+n} and {444+n}')})
            while not panel._pdf:
                app.processEvents()
                time.sleep(.003)
                if time.perf_counter()-start>120 or (panel._log and not panel._pdf):
                    raise RuntimeError(panel._log)
            ready=time.perf_counter()
            page=panel.doc.render(0,QSize(580,790))
            end=time.perf_counter()
            text=''.join(panel.doc.getAllText(0).text().split())
            assert not page.isNull() and f'{440+n}and{444+n}' in text
            elapsed.append(end-start)
            print(module,n,"load",round(ready-start,3),"draw",round(end-ready,3),
                  "reruns",panel._log.count("Rerunning TeX"),flush=True)
        print('median after first render',round(statistics.median(elapsed[1:]),3))
    finally:
        panel.shutdown()

if __name__=='__main__':
    measure(sys.argv[1] if len(sys.argv)>1 else 'preview')
