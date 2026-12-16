from __future__ import annotations

import sqlite3
import sys
import traceback
from datetime import datetime
from importlib.resources import files
from types import TracebackType

from PySide6.QtCore import QCoreApplication, QLockFile
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QMessageBox

from site_capture.gui.main_window import MainWindow
from site_capture.paths import application_data_directory
from site_capture.persistence import JobRepository


_A2Z_REGULAR_FONT_PATH = (
    files("site_capture")
    / "resources"
    / "fonts"
    / "a2z"
    / "에이투지체-4Regular.ttf"
)


class A2zFontLoadError(RuntimeError):
    pass


def load_a2z_font() -> str:
    font_id = QFontDatabase.addApplicationFont(str(_A2Z_REGULAR_FONT_PATH))
    if font_id == -1:
        raise A2zFontLoadError(
            f"에이투지체 글꼴을 불러올 수 없습니다: {_A2Z_REGULAR_FONT_PATH}"
        )

    families = QFontDatabase.applicationFontFamilies(font_id)
    # Windows와 FreeType은 같은 Regular 파일을 서로 다른 이름으로 등록한다.
    for family in families:
        if family in ("A2Z", "A2Z 4"):
            return family
    raise A2zFontLoadError(f"에이투지체 글꼴 패밀리를 찾을 수 없습니다: {families}")


def install_exception_handler() -> None:
    def handle_exception(
        exception_type: type[BaseException],
        exception: BaseException,
        traceback_object: TracebackType | None,
    ) -> None:
        error_text = "".join(
            traceback.format_exception(
                exception_type,
                exception,
                traceback_object,
            )
        )

        try:
            log_directory = application_data_directory() / "logs"
            log_directory.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            log_path = log_directory / f"error_{timestamp}.log"
            log_path.write_text(error_text, encoding="utf-8")
            message = (
                "프로그램 오류가 발생했습니다.\n\n"
                f"{exception}\n\n"
                f"오류 로그:\n{log_path}"
            )
        except OSError:
            message = (
                "프로그램 오류가 발생했습니다.\n\n"
                f"{exception}\n\n"
                "오류 로그 파일을 저장하지 못했습니다."
            )

        QMessageBox.critical(None, "프로그램 오류", message)

    sys.excepthook = handle_exception


def recover_interrupted_runs() -> None:
    JobRepository(
        application_data_directory() / "data" / "jobs.db"
    ).recover_interrupted_runs()


def main() -> int:
    QCoreApplication.setOrganizationName("SiteCapture")
    QCoreApplication.setApplicationName("SiteCapture")
    app = QApplication(sys.argv)
    if "--check-install" in sys.argv:
        try:
            load_a2z_font()
            return 0
        except A2zFontLoadError:
            return 1
    install_exception_handler()
    try:
        app.setFont(QFont(load_a2z_font()))
    except A2zFontLoadError:
        # 배포 파일이 손상된 경우에도 Qt 기본 글꼴로 실행한다.
        pass
    app.setStyle("Fusion")
    data_directory = application_data_directory()
    data_directory.mkdir(parents=True, exist_ok=True)
    instance_lock = QLockFile(str(data_directory / "site-capture.lock"))
    if not instance_lock.tryLock(0):
        QMessageBox.information(
            None,
            "Site Capture",
            "Site Capture가 이미 실행 중입니다.",
        )
        return 0
    try:
        try:
            recover_interrupted_runs()
        except (OSError, sqlite3.Error) as exc:
            QMessageBox.critical(
                None,
                "작업 이력 복구 실패",
                str(exc),
            )
            return 1

        window = MainWindow()
        window.show()
        return app.exec()
    finally:
        instance_lock.unlock()


if __name__ == "__main__":
    raise SystemExit(main())
