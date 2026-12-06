"""Collect upstream notices for the Windows release. Run in the build environment."""
import hashlib
from importlib.metadata import distribution
import json
from pathlib import Path
import posixpath
import shutil
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
CACHE = HERE.parent / ".release" / "notice-cache"
QT_URL = "https://download.qt.io/archive/qt/6.12/6.12.0/submodules/"
SOURCES = {
    "qtbase": "0529901575c413e34ded504eeda177c4a6dfd0dff1e39ed52c811dc5204b43c7",
    "qtimageformats": "664de2ba60a1e74105da844c061688ff5e6f8f046d5dd98e2d6b6ad3c553b4ca",
    "qtsvg": "a633ce8978543a7c72c1381d3a52bb424e8ba629882dfb39dfd29508cb4f125d",
}
TEXTS = {
    "gpl-3.0.txt": ("https://www.gnu.org/licenses/gpl-3.0.txt",
                    "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986"),
    "lgpl-3.0.txt": ("https://www.gnu.org/licenses/lgpl-3.0.txt",
                     "e3a994d82e644b03a792a930f574002658412f62407f5fee083f2555c5f23118"),
    "chromium.txt": ("https://raw.githubusercontent.com/chromium/chromium/140.0.7339.80/LICENSE",
                     "368cca1106be99d39ecd32a38d8305585d802a475effb66380b91ffc9bcf709b"),
}


def fetch(name, url, sha):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / name
    if not path.exists():
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            incoming = Path(tmp) / name
            with urlopen(url, timeout=120) as response, incoming.open("wb") as out:
                shutil.copyfileobj(response, out)
            incoming.replace(path)
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha:
            raise ValueError(f"Unexpected SHA-256 of {name}")
    return path


def qt_notices(out):
    for name, (url, sha) in TEXTS.items():
        shutil.copyfile(fetch(name,url,sha),out/name)
    # Include notices from the upstream modules, even when some dependencies
    # are optional. Work entirely within the ZIP, never extract its paths.
    for module, sha in SOURCES.items():
        name = f"{module}-everywhere-src-6.12.0.zip"
        with ZipFile(fetch(name, QT_URL+name, sha)) as archive:
            texts = {}
            for path in archive.namelist():
                if "/src/" not in path or not path.endswith("/qt_attribution.json"):
                    continue
                records = json.loads(archive.read(path), strict=False)
                texts[path] = archive.read(path)
                for info in records if isinstance(records,list) else [records]:
                    if info.get("LicenseFile"):
                        rel = posixpath.join(posixpath.dirname(path),info["LicenseFile"])
                    else:
                        rel = f'{path.split("/")[0]}/LICENSES/{info.get("LicenseId")}.txt'
                    rel = posixpath.normpath(rel)
                    if rel in archive.NameToInfo:
                        texts[rel] = archive.read(rel)
            if texts:
                with (out/f"{module}.txt").open("wb") as f:
                    for path,data in sorted(texts.items()):
                        f.write(b"\n\n=== "+path.encode()+b" ===\n\n"+data)


def package_notices(out):
    versions = ["CPython " + sys.version.split()[0]]
    for name in ("PySide6","PySide6_Pdf","shiboken6","Pillow","PyInstaller","pypdfium2"):
        dist = distribution(name)
        versions.append(f"{name} {dist.version}")
        if name in ("PySide6","PySide6_Pdf","shiboken6"):
            expected = "6.12.0.140" if name=="PySide6_Pdf" else "6.12.0"
            if dist.version != expected:
                raise ValueError("Update Qt notices and corresponding source links for this build")
            continue
        found = False
        for file in dist.files or ():
            if ".dist-info/licenses/" not in file.as_posix():
                continue
            rel = Path(file.as_posix().split(".dist-info/licenses/",1)[1])
            if rel.anchor or ".." in rel.parts:
                raise ValueError("Unexpected package license path")
            target = out/name/rel
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(file.locate(),target)
            found = True
        if not found:
            raise ValueError(f"No wheel licenses for {name}")

    base = Path(sys.base_prefix)
    license_file = next((base/name for name in ("LICENSE_PYTHON.txt","LICENSE.txt")
                         if (base/name).is_file()),None)
    if not license_file:
        raise ValueError("CPython license missing")
    shutil.copyfile(license_file,out/"Python.txt")

    # Conda distributes these libraries separately from the interpreter.
    if (base/"conda-meta").is_dir():
        for name in ("libffi","bzip2","libexpat","openssl","xz","sqlite","libzlib","vc14_runtime"):
            meta = next((base/"conda-meta").glob(name+"-*.json"))
            info = json.loads(meta.read_text("utf-8"))
            versions.append(f'{name} {info["version"]}')
            source = Path(info["link"]["source"])/"info"/"licenses"
            shutil.copytree(source,out/name,dirs_exist_ok=True)
    (out/"versions.txt").write_text("\n".join(versions)+"\n",encoding="utf-8")


def main(bundle):
    if not (bundle/"HCDS-Paper-Studio.exe").is_file():
        raise ValueError("Expected the portable build directory")
    if any(bundle.rglob("*irtual*eyboard*.dll")):
        raise ValueError("Exclude the unused Qt Virtual Keyboard plugin before packaging")
    out = bundle/"licenses"
    out.mkdir(exist_ok=True)
    shutil.copyfile(HERE/"THIRD-PARTY.md",out/"THIRD-PARTY.md")
    package_notices(out)
    qt_notices(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
