# Windows distribution notices and corresponding source

The MIT license covers HCDS Paper Studio. Bundled dependencies retain their own licenses. See the `licenses` directory in the Windows ZIP for license texts, attribution and `versions.txt`.

## Qt and Qt for Python

This application uses unmodified Qt and Qt for Python libraries, copyright The Qt Company Ltd. and other contributors, under the **GNU Lesser General Public License version 3**. Copies of the LGPL and the incorporated GPL are included as `lgpl-3.0.txt` and `gpl-3.0.txt`.

Download the corresponding source, including build scripts, without charge from the following upstream archives.

| Library | Corresponding source |
| --- | --- |
| Qt Core, Gui, Widgets, OpenGL, Network and platform plugins | [Qt Base 6.12.0](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qtbase-everywhere-src-6.12.0.zip) |
| Image and icon plugins | [Qt Image Formats 6.12.0](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qtimageformats-everywhere-src-6.12.0.zip), [Qt SVG 6.12.0](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qtsvg-everywhere-src-6.12.0.zip) |
| Qt PDF and PDF Widgets | [Qt WebEngine source archive 6.140.0 including Qt PDF](https://download.qt.io/archive/qtwebengine/6.140/6.140.0/src/qtwebengine-everywhere-src-6.140.0.zip) |
| PySide6 and Shiboken6 | [Qt for Python 6.12.0](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.0-src/pyside-setup-everywhere-src-6.12.0.zip) |

You may modify and replace these libraries and reverse-engineer the application to debug those modifications. Close the app, copy the unpacked distribution, and replace the matching DLLs, plugins or Python extension modules in `_internal/PySide6` and `_internal/shiboken6` with ABI-compatible builds. Retain the relative paths. The app does not require a signature on replacement libraries. You can also [build the application from source](https://github.com/HCDS-Lab-JEIU/HCDS-Paper-Studio) with your own Qt for Python installation. Use the release tag corresponding to your ZIP.

Qt includes third-party components. See [Qt's attributions](https://doc.qt.io/qt-6/licenses-used-in-qt.html) and [Qt PDF attributions](https://doc.qt.io/qt-6/qtpdf-licensing.html). The bundled notices cover some optional components too. This software is based in part on the work of the Independent JPEG Group.

## Other components

- [Python](https://www.python.org/downloads/source/) and its support libraries. See `Python.txt` and the component-specific license directories.
- [Pillow](https://github.com/python-pillow/Pillow) and its image codecs. See `Pillow/LICENSE`.
- [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) and [PDFium](https://pdfium.googlesource.com/pdfium/). See `pypdfium2` for license and build notices, including third-party libraries.
- [Tectonic](https://github.com/tectonic-typesetting/tectonic). The bundled engine has its own license. TeX packages downloaded at runtime have individual licenses.
- [PyInstaller](https://github.com/pyinstaller/pyinstaller). See `PyInstaller/COPYING.txt` for the bootloader distribution exception.
