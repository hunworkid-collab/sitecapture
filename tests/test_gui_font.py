from __future__ import annotations

import unittest
from unittest.mock import patch

from PySide6.QtGui import QFont, QFontInfo
from PySide6.QtWidgets import QApplication

from site_capture import app


class ApplicationFontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_load_a2z_font_registers_a2z_family(self) -> None:
        family = app.load_a2z_font()

        self.assertIn(family, ("A2Z", "A2Z 4"))
        self.assertEqual(QFontInfo(QFont(family)).family(), family)

    def test_install_check_validates_the_registered_font(self) -> None:
        with (
            patch.object(app, "QApplication"),
            patch.object(app.sys, "argv", ["SiteCapture.exe", "--check-install"]),
            patch.object(app, "QFontDatabase") as database,
        ):
            for font_id, families, expected in (
                (0, ["A2Z"], 0),
                (0, ["A2Z 4"], 0),
                (0, ["A2Z 5"], 1),
                (0, [], 1),
                (-1, ["A2Z"], 1),
            ):
                with self.subTest(font_id=font_id, families=families):
                    database.addApplicationFont.return_value = font_id
                    database.applicationFontFamilies.return_value = families
                    self.assertEqual(app.main(), expected)


if __name__ == "__main__":
    unittest.main()
