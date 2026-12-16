from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QToolButton

from site_capture.execution import BatchControl, BatchState, JobStatus, JobUpdate
from site_capture.gui.execution_view import ExecutionView
from site_capture.gui.main_window import MainWindow
from site_capture.manifest import CsvRecovery, ResultManifest
from site_capture.models import PageState, RunConfig
from site_capture.persistence import JobRepository


class MainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    @patch("site_capture.gui.main_window.QTimer.singleShot")
    def test_capture_estimate_updates_for_keywords_and_domains(self, _: object) -> None:
        window = MainWindow()
        self.addCleanup(window.close)

        window.execution_view.keyword_edit.setPlainText("첫째\n둘째\n셋째")
        window.execution_view.add_domain("example.com")

        self.assertEqual(
            window.execution_view.capture_estimate_label.text(),
            "키워드 3개 × 도메인 1개 = 총 3건 캡처 예정",
        )

    @patch("site_capture.gui.main_window.QTimer.singleShot")
    def test_start_shows_custom_validation_dialog_for_invalid_input(
        self,
        _: object,
    ) -> None:
        window = MainWindow()
        self.addCleanup(window.close)

        with patch(
            "site_capture.gui.main_window.show_validation_message",
        ) as show_validation_message:
            window._start(test_mode=False)

        show_validation_message.assert_called_once()
        self.assertIs(show_validation_message.call_args.args[0], window)

    @patch("site_capture.gui.main_window.QTimer.singleShot")
    def test_saved_file_cell_shows_name_and_full_path_tooltip(self, _: object) -> None:
        window = MainWindow()
        self.addCleanup(window.close)
        path = Path("C:/captures/2026-07-18/20260718_검색어.png")
        config = RunConfig(
            keywords=("검색어",),
            domains=("example.com",),
            output_root=Path("C:/captures"),
            profile_dir=Path("C:/profile"),
        )
        window._prepare_job_table(config)
        window._on_job_changed(
            JobUpdate(
                1,
                1,
                "검색어",
                "example.com",
                "site:example.com 검색어",
                JobStatus.SUCCESS,
                path=path,
            )
        )

        cell = window.results_view.job_table.cellWidget(0, 5)

        self.assertIsNotNone(cell)
        self.assertEqual(cell.toolTip(), str(path))
        self.assertEqual(cell.findChild(QLabel).text(), path.name)
        self.assertIsNotNone(cell.findChild(QToolButton))

    @patch("site_capture.gui.main_window.QTimer.singleShot")
    def test_invalid_legacy_job_can_only_be_kept_or_explicitly_cancelled(self, _: object) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = JobRepository(root / "jobs.db")
            run_id = repository.create_run(RunConfig(("one",), ("foo_bar.com",), root, root))
            window = MainWindow()
            self.addCleanup(window.close)
            chosen = "보존하고 닫기"

            def click(dialog: QMessageBox) -> int:
                self.assertIn("foo_bar.com", dialog.text())
                buttons = {button.text(): button for button in dialog.buttons()}
                self.assertEqual(set(buttons), {"보존하고 닫기", "남은 작업 취소"})
                self.assertIs(dialog.escapeButton(), buttons["보존하고 닫기"])
                self.assertIs(dialog.defaultButton(), buttons["보존하고 닫기"])
                buttons[chosen].click()
                return 0

            with patch.object(window, "_database", return_value=repository), patch.object(
                window, "_start"
            ) as start, patch.object(QMessageBox, "exec", new=click):
                window._check_resume_job()
                self.assertEqual(repository.latest_resumable_run_id(), run_id)
                chosen = "남은 작업 취소"
                window._check_resume_job()
                self.assertIsNone(repository.latest_resumable_run_id())
                self.assertEqual(repository.job_display_rows(run_id)[0][1], "cancelled")
                start.assert_not_called()

    @patch("site_capture.gui.main_window.QTimer.singleShot")
    def test_invalid_saved_keyword_offers_preservation_without_start(self, _: object) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = JobRepository(root / "jobs.db")
            run = repo.create_run(RunConfig(("one", "two"), ("example.com",), root, root))
            with sqlite3.connect(repo.db_path) as db:
                db.execute("UPDATE runs SET config_json = replace(config_json, ?, ?)", ("one", r'\"\"'))
            db.close()
            window = MainWindow()
            self.addCleanup(window.close)
            with patch.object(window, "_database", return_value=repo), patch.object(
                window, "_ask_resume_action", return_value=QMessageBox.ButtonRole.RejectRole
            ) as ask, patch.object(window, "_start") as start:
                window._check_resume_job()
            self.assertFalse(ask.call_args.kwargs["can_resume"])
            self.assertIn("따옴표", ask.call_args.args[0])
            start.assert_not_called()
            self.assertEqual(repo.pending_job_count(run), 2)

    @patch("site_capture.gui.main_window.QTimer.singleShot")
    def test_retry_invalid_directory_keeps_error_and_status(self, _: object) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = JobRepository(root / "jobs.db")
            output = root / "out"
            output.touch()
            run = repo.create_run(RunConfig(("one",), ("example.com",), output, root))
            repo.mark_job_failed(repo.pending_jobs(run)[0].id, ValueError("original"))
            repo.finalize_run(run, "done")
            window = MainWindow()
            self.addCleanup(window.close)
            window._current_run_id = run
            with patch.object(window, "_database", return_value=repo), patch(
                "site_capture.gui.main_window.show_validation_message"
            ) as warning:
                window._retry_failed_jobs()
            warning.assert_called_once()
            self.assertIsNone(window._thread)
            self.assertEqual(repo.job_display_rows(run), [(1, "failed", "", "original")])
            self.assertIsNone(repo.latest_resumable_run_id())

    @patch("site_capture.gui.main_window.QTimer.singleShot")
    def test_live_empty_result_is_success_and_only_filters_changed_row(self, _: object) -> None:
        window = MainWindow()
        self.addCleanup(window.close)
        window._prepare_job_table(RunConfig(("one", "two"), ("example.com",), Path("."), Path(".")))
        view = window.results_view
        view.status_filter_combo.setCurrentIndex(view.status_filter_combo.findData("success"))
        view.search_filter_edit.setText("one")
        self.assertTrue(view.job_table.isRowHidden(0))
        with patch.object(view, "_apply_row_filter", wraps=view._apply_row_filter) as filtered:
            window._on_job_changed(JobUpdate(
                1, 2, "one", "example.com", "site:example.com one", JobStatus.SUCCESS,
                page_state=PageState.NO_RESULTS.value,
            ))
        filtered.assert_called_once_with(0)
        self.assertFalse(view.job_table.isRowHidden(0))
        self.assertTrue(view.job_table.isRowHidden(1))
        self.assertEqual(view.job_table.item(0, 4).text(), "결과 없음")
        self.assertEqual(window.execution_view.recent_results_table.item(0, 2).text(), "결과 없음")

    @patch("site_capture.gui.main_window.QTimer.singleShot")
    def test_late_waiting_state_cannot_override_stop(self, _: object) -> None:
        window = MainWindow()
        self.addCleanup(window.close)
        window._control = BatchControl()
        window._thread = Mock()
        self.addCleanup(setattr, window, "_thread", None)
        window._control.prepare_user_action()
        window._on_state_changed(BatchState.USER_ACTION_REQUIRED.value, "확인")
        self.assertTrue(window.execution_view.pause_button.isEnabled())
        self.assertTrue(window.execution_view.user_action_button.isEnabled())
        window._request_stop()
        window._on_state_changed(BatchState.PAUSED.value, "일시정지")
        window._on_state_changed(BatchState.USER_ACTION_REQUIRED.value, "확인")
        self.assertEqual(window.execution_view.last_state, BatchState.STOPPING.value)
        self.assertFalse(window.execution_view.user_action_button.isEnabled())
        self.assertFalse(window.execution_view.stop_button.isEnabled())

class ExecutionViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_input_and_state_are_managed_by_execution_view(self) -> None:
        view = ExecutionView()
        self.addCleanup(view.close)

        view.set_keywords(("첫째", "둘째"))
        view.add_domain("example.com")
        view.set_run_state(BatchState.RUNNING.value, "작업을 실행합니다.", active=True)

        self.assertEqual(view.keywords(), ("첫째", "둘째"))
        self.assertEqual(view.domains(), ("example.com",))
        self.assertEqual(
            view.capture_estimate_label.text(),
            "키워드 2개 × 도메인 1개 = 총 2건 캡처 예정",
        )
        self.assertEqual(view.state_label.text(), "실행 중")
        self.assertTrue(view.pause_button.isEnabled())


if __name__ == "__main__":
    unittest.main()


class CsvRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    @patch("site_capture.gui.main_window.QTimer.singleShot")
    def test_startup_recovers_last_completed_job_without_resume_prompt(self, _timer: object) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = JobRepository(root / "jobs.db")
            run_id = repo.create_run(RunConfig(("one",), ("example.com",), root, root))
            job = repo.pending_jobs(run_id)[0]
            error = ValueError("test")
            row = ResultManifest(root).failure_row(
                sequence=1, keyword="one", domain=job.domain, query=job.query, error=error
            )
            repo.mark_job_failed(job.id, error, csv_row=row)
            window = MainWindow()
            self.addCleanup(window.close)
            with patch.object(window, "_database", return_value=repo), patch.object(
                window, "_ask_resume_action"
            ) as prompt:
                window._check_resume_job()
                window._check_resume_job()
            prompt.assert_not_called()
            self.assertEqual(repo.pending_csv_roots(), [])
            path = next(root.glob("*/results.csv"))
            self.assertEqual(len(path.read_text(encoding="utf-8-sig").splitlines()), 2)

    @patch("site_capture.gui.main_window.QTimer.singleShot")
    def test_csv_warning_and_recovery_action(self, _timer: object) -> None:
        from site_capture.execution import BatchSummary

        window = MainWindow()
        self.enterContext(patch.object(window, "_database"))
        self.addCleanup(window.close)
        with patch("site_capture.gui.main_window.QMessageBox.warning") as warning:
            window._on_worker_finished(BatchSummary(total=1, completed=1, succeeded=1, csv_failures=1))
        warning.assert_called_once()
        self.assertIn("CSV 기록 실패 1건", window.execution_view.completion_detail_label.text())
        with patch("site_capture.gui.main_window.ResultManifest.retry_pending", return_value=CsvRecovery(1)) as retry, patch(
            "site_capture.gui.main_window.QMessageBox.information"
        ) as info:
            window.settings_view.retry_csv_button.click()
        retry.assert_called_once()
        info.assert_called_once()

        report = CsvRecovery(2, 1, ["손상된 복구 파일"])
        with patch("site_capture.gui.main_window.ResultManifest.retry_pending", return_value=report), patch(
            "site_capture.gui.main_window.QMessageBox.warning"
        ) as warning, patch.object(window, "_append_log") as log:
            window.settings_view.retry_csv_button.click()
        self.assertIn("복구 2건, 중복 1건, 실패 1건", warning.call_args.args[2])
        log.assert_any_call(report.errors[0])
