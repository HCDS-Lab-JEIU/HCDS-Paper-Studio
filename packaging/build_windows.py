"""Build the portable Windows distribution. Run from a clean, reviewed checkout."""
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".release"
NAME = "HCDS-Paper-Studio"
VERSION = "2026.12.06.1"
APP = WORK / "dist" / NAME
ARCHIVE = WORK / (NAME + "-Windows-x64.zip")
ENGINE_SHA = "99ffcfdbf1ebf8bdda9e791942e3d06aedb12463fddc33f07de6f5211c8bf08d"
SAMPLE = "The Geometry of Sound"
RESOURCES = ["LICENSE", "agent.md", *(SAMPLE+"/"+s+".tex" for s in ("main","style","wave"))]


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def copy(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(src,dst)


def trim_qt():
    # This QWidget app does not use Qt Quick or the GPL-only virtual keyboard.
    plugins=APP/"_internal"/"PySide6"
    ignored={"qtvirtualkeyboardplugin.dll","qt6virtualkeyboard.dll","qt6quick.dll",
             "opengl32sw.dll","qtiff.dll","qtga.dll","qicns.dll","qwbmp.dll"}
    for file in plugins.rglob("*"):
        name=file.name.lower()
        if file.is_file() and (name in ignored or name.startswith(("qt6qml","qtvirtualkeyboard_"))):
            if file.resolve()!=file:
                raise ValueError("Unexpected link in build")
            file.unlink()


def build():
    if os.name!="nt" or struct.calcsize("P")!=8:
        raise SystemExit("Build with Windows x64 Python 3.11 or later.")
    engine=WORK/"tools/tectonic.exe"
    if sha(engine)!=ENGINE_SHA:
        raise SystemExit("Unexpected Tectonic executable")
    if APP.exists():
        raise SystemExit("Use an empty .release/dist to avoid including leftover files.")
    ver=WORK/"version.txt"
    numbers=tuple(map(int, VERSION.split(".")))
    numbers+= (0,) * (4-len(numbers))
    ver.write_text(f"""VSVersionInfo(ffi=FixedFileInfo(filevers={numbers},prodvers={numbers}),
kids=[StringFileInfo([StringTable('040904B0', [
StringStruct('ProductName','HCDS Paper Studio'), StringStruct('CompanyName','HCDS-Lab-JEIU'),
StringStruct('FileDescription','HCDS Paper Studio'), StringStruct('FileVersion','{VERSION}'),
StringStruct('ProductVersion','{VERSION}'),StringStruct('OriginalFilename','{NAME}.exe')])]),
VarFileInfo([VarStruct('Translation',[1033,1200])])])""",encoding="utf-8")
    args=[sys.executable,"-m","PyInstaller","--onedir","--windowed","--noupx",
          "--name",NAME,"--version-file",str(ver),"--icon",str(ROOT/"packaging"/(NAME+".ico")),
          "--workpath",str(WORK/"build"),"--distpath",str(WORK/"dist"),"--specpath",str(WORK)]
    for name in ("numpy","pandas","matplotlib","scipy","cv2","torch","tensorflow","IPython",
                 "tkinter","PyQt6","PyQt5","PySide2","pytest","lxml","setuptools"):
        args.extend(["--exclude-module",name])
    subprocess.run([*args,str(ROOT/"app.py")],cwd=ROOT,check=True)
    trim_qt()
    copy(engine,APP/"tools/tectonic.exe")
    for rel in RESOURCES:
        copy(ROOT/rel,APP/rel)


def pack():
    if sha(APP/"tools/tectonic.exe")!=ENGINE_SHA:
        raise SystemExit("Tectonic changed")
    for rel in RESOURCES:
        if sha(APP/rel)!=sha(ROOT/rel):
            raise SystemExit(f"Resource mismatch: {rel}")
    notice=WORK/"tools/licenses/TECTONIC-LICENSE.txt"
    if sha(notice)!="814a258f76e420b25cb3c07172eb2b3956f34cefbf0a650413b78e65c425f306":
        raise SystemExit("Unexpected Tectonic license")
    copy(notice,APP/"licenses/Tectonic/LICENSE")
    (APP/"licenses/Tectonic/SOURCE.txt").write_text(
        "Tectonic 0.17.0 (unmodified Windows x64 release)\n"
        "https://github.com/tectonic-typesetting/tectonic/tree/tectonic%400.17.0\n",
        encoding="ascii")
    subprocess.run([sys.executable,str(ROOT/"packaging/notices.py"),str(APP)],check=True)
    with zipfile.ZipFile(ARCHIVE,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for file in sorted(APP.rglob("*")):
            if not file.is_file():
                continue
            name=file.relative_to(APP).as_posix()
            if (file.resolve()!=file or name not in [*RESOURCES,NAME+".exe","tools/tectonic.exe"]
                    and not name.startswith(("_internal/","licenses/"))):
                raise ValueError("Unexpected file: "+name)
            z.write(file,NAME+"/"+name)
    (WORK/"SHA256SUMS.txt").write_text(f"{sha(ARCHIVE)}  {ARCHIVE.name}\n",encoding="ascii",newline="\n")
    print(ARCHIVE.name,ARCHIVE.stat().st_size,sha(ARCHIVE))


if __name__=="__main__":
    if sys.argv[1:]==["build"]:
        build()
    elif sys.argv[1:]==["pack"]:
        pack()
    else:
        raise SystemExit("Usage: build_windows.py build|pack")
