# Third-party notices

GeoTrace's MIT license covers first-party source, documentation and synthetic examples. Dependencies retain their respective copyrights and licenses. The packaging script collects available license files from the pinned distributions under `third-party-licenses/`. The `licenses/` directory in source includes the GNU GPLv3 and LGPLv3 texts and the Python 3.12 license.

| Component | License and provenance |
| --- | --- |
| CPython 3.12 | Python Software Foundation license and incorporated historical notices. [CPython license](https://github.com/python/cpython/blob/v3.12.10/LICENSE) |
| PySide6 Essentials and Shiboken 6.8.3 | Qt for Python, used under LGPLv3 where available. GeoTrace loads the libraries dynamically. [Qt for Python licensing](https://doc.qt.io/qtforpython-6/considerations.html#licensing) · [Qt for Python 6.8.3 source](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.8.3-src/) |
| Qt 6.8.3 | Qt open-source modules distributed as shared libraries with their applicable licenses and bundled third-party notices. [Qt licensing](https://doc.qt.io/qt-6/licensing.html) · [Qt 6.8.3 source archives](https://download.qt.io/official_releases/qt/6.8/6.8.3/submodules/) · [Qt Base third-party licenses](https://doc.qt.io/qt-6/qtbase-licensing.html) |
| NumPy 2.2.6 and SciPy 1.15.3 | BSD-3-Clause with notices for code and libraries bundled in platform wheels. [NumPy license](https://github.com/numpy/numpy/blob/v2.2.6/LICENSE.txt) · [SciPy license](https://github.com/scipy/scipy/blob/v1.15.3/LICENSE.txt) |
| PyProj 3.7.1 and PROJ | MIT for PyProj and the PROJ library, with upstream data and bundled-component notices. [PyProj license](https://github.com/pyproj4/pyproj/blob/3.7.1/LICENSE) · [PROJ license](https://proj.org/about.html#license) |
| PyQtGraph 0.13.7 | MIT. [PyQtGraph license](https://github.com/pyqtgraph/pyqtgraph/blob/pyqtgraph-0.13.7/LICENSE.txt) |
| defusedxml 0.7.1 | PSF-2.0. [defusedxml license](https://github.com/tiran/defusedxml/blob/v0.7.1/LICENSE) |
| certifi | MPL-2.0. [certifi source and license](https://github.com/certifi/python-certifi) |
| PyInstaller bootloader and runtime | GPL-2.0-or-later with the PyInstaller distribution exception. [PyInstaller license](https://github.com/pyinstaller/pyinstaller/blob/v6.14.2/COPYING.txt) |

For a portable distribution, keep the license and notice files alongside the executable. Qt/PySide libraries remain replaceable in the on-directory bundle with ABI-compatible builds. The LGPL permissions for modifying or replacing those libraries and debugging those modifications apply. Matching sources for the unmodified Qt and PySide libraries are at the versioned upstream locations above.
