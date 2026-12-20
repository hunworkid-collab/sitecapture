# Third-party notices

## A2Z font

This application bundles the A2Z Regular font file. The font's official
distribution identifies its license as the SIL Open Font License 1.1 (OFL-1.1).

- Source: https://github.com/Freesentation/A2Z
- Font family: A2Z (에이투지체)
- Version: 1.001
- Designer: 이주임
- License: SIL Open Font License 1.1

The official font page states that commercial use, embedding, modification, and
redistribution are permitted, while selling the font itself is not.

The full license text is available at:
https://openfontlicense.org/open-font-license-official-text/

## PySide6 (Qt for Python)

The Windows executable built with `build_exe.bat` bundles PySide6 and the Qt
libraries it uses. The source code of this application does not include them;
they are installed from PyPI as a dependency.

- Project: PySide6 / Qt for Python, by The Qt Company Ltd.
- Version: 6.8 or later, below 7.0 (see `pyproject.toml`)
- License: GNU Lesser General Public License v3.0 (LGPL-3.0)
- Source: https://code.qt.io/cgit/pyside/pyside-setup.git/ and
  https://download.qt.io/official_releases/QtForPython/
- Qt source: https://download.qt.io/official_releases/qt/

The full license texts are available at:

- LGPL-3.0: https://www.gnu.org/licenses/lgpl-3.0.html
- GPL-3.0 (referenced by LGPL-3.0): https://www.gnu.org/licenses/gpl-3.0.html

Site Capture uses PySide6 without modification. In the folder-type build, the
PySide6 and Qt library files sit in the distribution folder and can be replaced
with compatible versions.
