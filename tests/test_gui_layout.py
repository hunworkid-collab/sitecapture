from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import Mock

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase, QGuiApplication
from PySide6.QtWidgets import QApplication, QHeaderView, QScrollArea, QStyle, QStyleOptionGroupBox

from site_capture.execution import BatchState, JobStatus, JobUpdate, BatchSummary
from site_capture.gui.main_window import MainWindow
from site_capture.gui.theme import GUI_STYLE_SHEET
from site_capture.models import RunConfig


class MainWindowLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_main_window_separates_execution_results_and_settings(self) -> None:
        window = MainWindow()

        self.assertEqual(window.workspace_tabs.count(), 4)
        self.assertEqual(
            [window.workspace_tabs.tabText(index) for index in range(4)],
            ["실행", "결과", "로그", "설정"],
        )
        self.assertEqual(window.help_button.text(), "도움말")
        self.assertTrue(window.help_dialog.isModal())
        self.assertIn("캡처 시작", window.help_actions_label.text())
        self.assertIn("Chrome 확인 완료", window.help_actions_label.text())
        self.assertEqual(window.footer_label.text(), "Copyright © HUNHUN")
        self.assertTrue(
            window.footer_label.alignment() & Qt.AlignmentFlag.AlignHCenter
        )
        self.assertEqual(window.execution_view.start_button.objectName(), "primaryButton")
        self.assertTrue(window.settings_view.advanced_settings.isCheckable())
        self.assertTrue(window.settings_view.advanced_settings.isChecked())
        self.assertFalse(window.settings_view.advanced_content.isHidden())
        self.assertLessEqual(window.settings_view.delay_spin.maximumWidth(), 240)
        self.assertLessEqual(window.settings_view.timeout_spin.maximumWidth(), 240)
        self.assertLessEqual(window.settings_view.viewport_width_spin.maximumWidth(), 220)
        self.assertLessEqual(window.settings_view.viewport_height_spin.maximumWidth(), 220)

        window.settings_view.advanced_settings.setChecked(False)

        self.assertTrue(window.settings_view.advanced_content.isHidden())

        window.close()

    def test_domain_list_recent_results_and_completion_card(self) -> None:
        window = MainWindow()

        window.execution_view.add_domain("Example.COM")
        window.results_view.job_table.setRowCount(1)
        window._on_job_changed(
            JobUpdate(
                1,
                1,
                "키워드",
                "example.com",
                "site:example.com 키워드",
                JobStatus.SUCCESS,
            )
        )
        window._on_worker_finished(
            BatchSummary(total=1, completed=1, succeeded=1)
        )

        self.assertEqual(window.execution_view.domain_list.count(), 1)
        self.assertEqual(window.execution_view.domain_list.item(0).text(), "example.com")
        self.assertEqual(window.execution_view.recent_results_table.rowCount(), 1)
        self.assertFalse(window.execution_view.completion_card.isHidden())

        window.close()

    def test_text_heavy_sections_wrap_and_scroll(self) -> None:
        window = MainWindow()
        self.addCleanup(window.close)

        self.assertTrue(window.header_subtitle.wordWrap())
        self.assertTrue(window.execution_view.detail_label.wordWrap())
        self.assertFalse(window.execution_view.count_label.wordWrap())
        self.assertTrue(window.execution_view.completion_detail_label.wordWrap())
        self.assertGreaterEqual(window.execution_view.control_buttons_layout.rowCount(), 2)
        self.assertEqual(window.execution_view.execution_columns_layout.count(), 2)
        self.assertEqual(window.execution_view.execution_columns_layout.stretch(0), 1)
        self.assertEqual(window.execution_view.execution_columns_layout.stretch(1), 1)
        self.assertEqual(
            int(window.execution_view.execution_columns_layout.itemAt(0).alignment()),
            0,
        )
        self.assertEqual(
            int(window.execution_view.execution_columns_layout.itemAt(1).alignment()),
            0,
        )
        self.assertEqual(window.size().width(), 1500)
        self.assertEqual(window.size().height(), 1000)
        window.show()
        self.application.processEvents()
        self.assertEqual(
            window.execution_view.execution_scroll_area.verticalScrollBar().maximum(),
            0,
        )
        self.assertIsInstance(window.settings_view.settings_scroll_area, QScrollArea)
        self.assertIsInstance(window.results_view.results_scroll_area, QScrollArea)

    def test_progress_summary_uses_two_intentional_lines(self) -> None:
        window = MainWindow()
        self.addCleanup(window.close)

        window._on_progress_changed(2, 5, 1, 1)

        self.assertEqual(
            window.execution_view.count_label.text(),
            "완료 2 / 5 · 성공 1 · 실패 1",
        )

    def test_recent_results_table_fills_remaining_card_height(self) -> None:
        window = MainWindow()
        self.addCleanup(window.close)
        window.results_view.job_table.setRowCount(2)

        for update in (
            JobUpdate(1, 1, "고구마", "example.com", "site:example.com 고구마", JobStatus.SUCCESS),
            JobUpdate(2, 2, "감자", "example.com", "site:example.com 감자", JobStatus.SUCCESS),
        ):
            window._on_job_changed(update)

        header = window.execution_view.recent_results_table.horizontalHeader()
        self.assertTrue(window.execution_view.recent_results_table.verticalHeader().isHidden())
        self.assertTrue(
            all(
                header.sectionResizeMode(column)
                is QHeaderView.ResizeMode.Stretch
                for column in range(3)
            )
        )
        self.assertEqual(
            window.execution_view.recent_results_table.item(0, 2).textAlignment(),
            int(Qt.AlignmentFlag.AlignCenter),
        )
        window.show()
        self.application.processEvents()
        self.assertGreater(window.execution_view.recent_results_table.height(), 200)

    def test_job_results_table_hides_duplicate_row_numbers_and_stays_compact(self) -> None:
        window = MainWindow()
        self.addCleanup(window.close)
        window.results_view.job_table.setRowCount(3)
        window.results_view.resize_to_rows()

        self.assertTrue(window.results_view.job_table.verticalHeader().isHidden())
        self.assertLess(window.results_view.job_table.maximumHeight(), 180)

    def test_clear_log_button_removes_displayed_messages(self) -> None:
        window = MainWindow()
        self.addCleanup(window.close)
        window._append_log("test message")

        window.log_view.clear_log_button.click()

        self.assertEqual(window.log_view.log_edit.toPlainText(), "")

    def test_clear_log_button_shares_the_log_description_row(self) -> None:
        window = MainWindow()
        self.addCleanup(window.close)

        self.assertIs(
            window.log_view.log_header_layout.itemAt(0).widget(),
            window.log_view.log_help_label,
        )
        self.assertIs(
            window.log_view.log_header_layout.itemAt(2).widget(),
            window.log_view.clear_log_button,
        )
        self.assertIs(
            window.log_view.log_header_layout.itemAt(3).widget(),
            window.log_view.copy_log_button,
        )

    def test_copy_log_button_copies_logs_and_console_uses_system_fixed_font(self) -> None:
        window = MainWindow()
        self.addCleanup(window.close)
        window._append_log("첫 번째 로그")
        window._append_log("두 번째 로그")

        window.log_view.copy_log_button.click()

        clipboard = QGuiApplication.clipboard()
        self.assertIsNotNone(clipboard)
        self.assertEqual(clipboard.text(), window.log_view.log_edit.toPlainText())
        self.assertIn("첫 번째 로그", clipboard.text())
        self.assertNotIn("D2Coding", GUI_STYLE_SHEET)
        self.assertEqual(
            window.log_view.log_edit.font().family(),
            QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family(),
        )

    def test_results_filtering_includes_no_results_captured_and_resets_on_new_run(
        self,
    ) -> None:
        window = MainWindow()
        self.addCleanup(window.close)
        results = window.results_view
        window.workspace_tabs.setCurrentWidget(results)
        window.show()
        self.application.processEvents()
        self.assertGreaterEqual(results.search_filter_edit.width(), 240)

        config = RunConfig(
            keywords=("사과", "배"),
            domains=("alpha.com", "beta.com"),
            output_root=Path("/tmp/out"),
            profile_dir=Path("/tmp/profile"),
        )
        total = results.prepare_jobs(config)
        self.assertEqual(total, 4)

        results.restore_jobs(
            [
                (1, "success", "/tmp/1.png", ""),
                (2, "no_results_captured", "/tmp/2.png", "검색 결과 없음"),
                (3, "failed", "", "오류 발생"),
                (4, "running", "", ""),
            ]
        )

        self.assertEqual(results.job_table.item(1, 4).text(), "결과 없음")
        self.assertEqual(
            results.job_table.item(1, 4).foreground().color(),
            QColor("#15803D"),
        )

        results.status_filter_combo.setCurrentIndex(
            results.status_filter_combo.findData("success")
        )
        self.assertFalse(results.job_table.isRowHidden(0))
        self.assertFalse(results.job_table.isRowHidden(1))
        self.assertTrue(results.job_table.isRowHidden(2))
        self.assertTrue(results.job_table.isRowHidden(3))

        results.status_filter_combo.setCurrentIndex(
            results.status_filter_combo.findData("failed")
        )
        self.assertTrue(results.job_table.isRowHidden(0))
        self.assertTrue(results.job_table.isRowHidden(1))
        self.assertFalse(results.job_table.isRowHidden(2))
        self.assertTrue(results.job_table.isRowHidden(3))

        results.status_filter_combo.setCurrentIndex(
            results.status_filter_combo.findData("active")
        )
        self.assertTrue(results.job_table.isRowHidden(0))
        self.assertTrue(results.job_table.isRowHidden(1))
        self.assertTrue(results.job_table.isRowHidden(2))
        self.assertFalse(results.job_table.isRowHidden(3))

        results.status_filter_combo.setCurrentIndex(0)
        results.search_filter_edit.setText("beta.com")
        self.assertTrue(results.job_table.isRowHidden(0))
        self.assertFalse(results.job_table.isRowHidden(1))
        self.assertTrue(results.job_table.isRowHidden(2))
        self.assertFalse(results.job_table.isRowHidden(3))

        results.status_filter_combo.setCurrentIndex(
            results.status_filter_combo.findData("failed")
        )
        results.prepare_jobs(config)

        self.assertEqual(results.status_filter_combo.currentIndex(), 0)
        self.assertEqual(results.search_filter_edit.text(), "")
        self.assertTrue(
            all(not results.job_table.isRowHidden(row) for row in range(4))
        )

    def test_header_status_pill_and_progress_percent_label(self) -> None:
        window = MainWindow()
        self.addCleanup(window.close)
        thread = Mock()
        thread.isRunning.return_value = True
        window._thread = thread
        self.addCleanup(setattr, window, "_thread", None)

        window._apply_state(BatchState.IDLE.value, "대기")
        self.assertEqual(window.header_status_pill.text(), "대기")
        self.assertEqual(window.header_status_pill.property("status"), "idle")
        self.assertEqual(window.execution_view.progress_percent_label.text(), "0%")

        window._on_state_changed(BatchState.RUNNING.value, "실행 중")
        window._on_progress_changed(2, 5, 2, 0)
        self.assertEqual(window.header_status_pill.text(), "실행 중 · 2/5")
        self.assertEqual(window.header_status_pill.property("status"), "running")
        self.assertEqual(window.execution_view.progress_percent_label.text(), "40%")

        window._on_state_changed(BatchState.PAUSED.value, "일시정지")
        window._on_progress_changed(2, 5, 2, 0)
        self.assertEqual(window.header_status_pill.text(), "일시정지")
        self.assertEqual(window.header_status_pill.property("status"), "warning")

        window._on_state_changed(BatchState.USER_ACTION_REQUIRED.value, "사용자 확인")
        window._on_progress_changed(3, 5, 3, 0)
        self.assertEqual(window.header_status_pill.text(), "사용자 조치 필요")
        self.assertEqual(window.header_status_pill.property("status"), "warning")
        self.assertEqual(window.execution_view.progress_percent_label.text(), "60%")

        window._on_state_changed(BatchState.RUNNING.value, "재개")
        window._on_progress_changed(5, 5, 5, 0)
        self.assertEqual(window.header_status_pill.text(), "실행 중 · 5/5")
        self.assertEqual(window.execution_view.progress_percent_label.text(), "100%")

        window.execution_view.reset_run(4)
        self.assertEqual(window.execution_view.progress_percent_label.text(), "0%")

    def test_tab_bar_row_background_and_advanced_settings_title_stay_aligned(self) -> None:
        window = MainWindow()
        self.addCleanup(window.close)
        window.show()
        self.application.processEvents()

        self.assertTrue(
            window.workspace_tabs.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        )
        image = window.grab().toImage()
        tab_y = (
            window.workspace_tabs.mapTo(window, window.workspace_tabs.tabBar().pos()).y()
            + 10
        )
        self.assertEqual(image.pixelColor(10, tab_y).name(), "#ffffff")
        self.assertEqual(
            image.pixelColor(window.width() - 20, tab_y).name(),
            "#ffffff",
        )

        window.workspace_tabs.setCurrentWidget(window.settings_view)
        self.application.processEvents()
        group = window.settings_view.advanced_settings
        option = QStyleOptionGroupBox()
        group.initStyleOption(option)
        frame_rect = group.style().subControlRect(
            QStyle.ComplexControl.CC_GroupBox,
            option,
            QStyle.SubControl.SC_GroupBoxFrame,
            group,
        )
        title_rect = group.style().subControlRect(
            QStyle.ComplexControl.CC_GroupBox,
            option,
            QStyle.SubControl.SC_GroupBoxLabel,
            group,
        )
        self.assertEqual(frame_rect.top(), 0)
        self.assertGreaterEqual(title_rect.top(), frame_rect.top() + 8)
