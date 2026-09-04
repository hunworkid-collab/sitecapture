from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from site_capture import app as gui_main


class ExceptionLogTests(unittest.TestCase):
    def test_unhandled_exception_is_written_to_application_log(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            previous_hook = sys.excepthook
            try:
                with patch(
                    "PySide6.QtWidgets.QMessageBox.critical"
                ) as critical, patch.dict(
                    gui_main.__dict__,
                    {"application_data_directory": lambda: Path(directory)},
                ):
                    gui_main.install_exception_handler()
                    try:
                        raise RuntimeError("stage4 failure")
                    except RuntimeError as error:
                        sys.excepthook(type(error), error, error.__traceback__)
            finally:
                sys.excepthook = previous_hook

            logs = list((Path(directory) / "logs").glob("error_*.log"))

            self.assertEqual(len(logs), 1)
            self.assertIn("RuntimeError: stage4 failure", logs[0].read_text(encoding="utf-8"))
            critical.assert_called_once()


class SingleInstanceTests(unittest.TestCase):
    def test_main_exits_when_lock_is_already_held(self) -> None:
        with tempfile.TemporaryDirectory() as directory, patch.object(
            gui_main, "QApplication"
        ), patch.object(
            gui_main, "load_a2z_font", return_value="A2Z"
        ), patch.object(
            gui_main, "install_exception_handler"
        ), patch.object(
            gui_main, "application_data_directory", return_value=Path(directory)
        ), patch.object(
            gui_main, "QLockFile"
        ) as lock_type, patch.object(
            gui_main, "recover_interrupted_runs"
        ) as recover, patch.object(
            gui_main.QMessageBox, "information"
        ) as information:
            lock_type.return_value.tryLock.return_value = False

            exit_code = gui_main.main()

        self.assertEqual(exit_code, 0)
        lock_type.return_value.tryLock.assert_called_once_with(0)
        information.assert_called_once()
        recover.assert_not_called()
        lock_type.return_value.unlock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
