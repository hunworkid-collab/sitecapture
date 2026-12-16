from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QLockFile

from site_capture.cli import main
from site_capture.errors import CaptureError
from site_capture.execution import BatchControl, RunnerCallbacks
from site_capture.manifest import ResultManifest
from site_capture.models import CaptureRect, CaptureResult, PageState, RunConfig
from site_capture.runner import BatchRunner


class ResultManifestTests(unittest.TestCase):
    def _result(self, state: PageState = PageState.SEARCH_RESULTS) -> CaptureResult:
        return CaptureResult(
            keyword="테스트키워드",
            domain="example.com",
            query="site:example.com 테스트키워드",
            state=state,
            path=Path("C:/captures/2026-07-17_테스트키워드.png"),
            search_url="https://www.google.com/search?q=테스트키워드",
            captured_at="2026-07-17T15:20:11+09:00",
            rect=CaptureRect(0, 0, 802, 1115, "#search"),
            png_width=802,
            png_height=1115,
            sha256="a" * 64,
        )

    def test_append_success_and_failure_uses_one_daily_csv(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manifest = ResultManifest(Path(directory))
            csv_path = manifest.append_success(
                sequence=1,
                keyword="테스트키워드",
                domain="example.com",
                query="site:example.com 테스트키워드",
                result=self._result(),
            )
            manifest.append_success(
                sequence=2,
                keyword="테스트키워드",
                domain="public.example.com",
                query="site:public.example.com 테스트키워드",
                result=self._result(PageState.NO_RESULTS),
            )
            with patch("site_capture.manifest.datetime") as datetime_type:
                datetime_type.now.return_value = datetime.fromisoformat(
                    "2026-07-17T15:20:11+09:00"
                )
                manifest.append_failure(
                    sequence=3,
                    keyword="테스트키워드",
                    domain="example.com",
                    query="site:example.com 테스트키워드",
                    error=ValueError("capture failed"),
                )

            self.assertEqual(csv_path, Path(directory) / "2026-07-17" / "results.csv")
            with csv_path.open("r", encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file))

            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0]["status"], "success")
            self.assertEqual(rows[1]["status"], "no_results_captured")
            self.assertEqual(rows[2]["status"], "failed")
            self.assertEqual(rows[2]["error_type"], "ValueError")
            self.assertEqual(rows[2]["error_message"], "capture failed")
            self.assertEqual(rows[0]["capture_selector"], "#search")
            self.assertEqual(rows[0]["png_width"], "802")

    def test_csv_recovery_isolates_bad_files_and_dates_and_reports_all_outcomes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def pending(day: str, filename: str, data: str) -> Path:
                target = root / day / ".csv-pending" / filename
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(data, encoding="utf-8")
                return target

            row = dict.fromkeys(ResultManifest.FIELDNAMES, "") | {"sequence": 1, "keyword": "one"}
            damaged = pending("2026-07-15", "01-broken.json", "{")
            valid = pending("2026-07-15", "02-valid.json", json.dumps(row))
            duplicate = pending("2026-07-15", "03-duplicate.json", json.dumps(row))
            bad_value = pending("2026-07-15", "04-wrong-value.json", json.dumps(row | {"sequence": {}}))
            bad_day = pending("2026-07-16", "01-valid.json", json.dumps(row))
            bad_csv = bad_day.parent.parent / "results.csv"
            bad_csv.write_text("invalid header\n", encoding="utf-8")
            locked_day = pending("2026-07-17", "01-valid.json", json.dumps(row))
            other_day = pending("2026-07-18", "01-valid.json", json.dumps(row))
            lock = QLockFile(str(locked_day.parent.parent / "results.csv.lock"))
            self.assertTrue(lock.tryLock(0))
            stdout, stderr = io.StringIO(), io.StringIO()
            try:
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    exit_status = main(["--retry-csv", "--output-dir", directory])
            finally:
                lock.unlock()
            self.assertEqual(exit_status, 2)
            self.assertIn("복구 2건, 중복 1건, 실패 4건", stdout.getvalue())
            for source in (damaged, bad_value, bad_day, locked_day):
                self.assertTrue(source.is_file())
                self.assertIn(str(source), stderr.getvalue())
            self.assertFalse(valid.exists())
            self.assertFalse(duplicate.exists())
            self.assertFalse(other_day.exists())
            self.assertEqual(damaged.read_text(encoding="utf-8"), "{")
            self.assertEqual(bad_csv.read_text(encoding="utf-8"), "invalid header\n")
            for recorded in (valid, other_day):
                with (recorded.parent.parent / "results.csv").open(encoding="utf-8-sig", newline="") as file:
                    self.assertEqual([item["keyword"] for item in csv.DictReader(file)], ["one"])

            subsequent = ResultManifest(root).retry_pending()
            self.assertEqual((subsequent.recovered, subsequent.duplicates, subsequent.failed), (1, 0, 3))

    def test_append_and_recovery_preserve_last_record_without_newline(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manifest = ResultManifest(Path(directory))
            args = dict(keyword="one", domain="example.com", query="site:example.com one", result=self._result())
            path = manifest.append_success(sequence=1, **args)
            path.write_bytes(path.read_bytes().rstrip(b"\r\n"))
            manifest.append_success(sequence=2, **args)
            path.write_bytes(path.read_bytes().rstrip(b"\r\n"))
            with patch.object(manifest, "_write_row", side_effect=PermissionError), self.assertRaises(OSError):
                manifest.append_success(sequence=3, **args)
            report = manifest.retry_pending()
            self.assertEqual((report.recovered, report.failed), (1, 0))
            with path.open(encoding="utf-8-sig", newline="") as file:
                rows = list(csv.reader(file))
            self.assertEqual([len(row) for row in rows], [len(manifest.FIELDNAMES)] * 4)
            self.assertEqual([row[1] for row in rows[1:]], ["1", "2", "3"])

    def _config(self, directory: str) -> RunConfig:
        root = Path(directory)
        return RunConfig(
            keywords=("테스트키워드",),
            domains=("example.com",),
            output_root=root / "output",
            profile_dir=root / "profile",
            search_mode="direct-url",
            delay_between_jobs_seconds=0,
        )

    def _browser_patches(self) -> tuple[MagicMock, MagicMock, MagicMock, MagicMock]:
        session = MagicMock()
        session.get_page_target.return_value = {"webSocketDebuggerUrl": "ws://test"}
        cdp = MagicMock()
        page = MagicMock()
        chrome = MagicMock(return_value=session)
        return session, cdp, page, chrome

    def test_runner_records_success_in_results_csv(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            session, cdp, page, chrome = self._browser_patches()
            config = self._config(directory)
            result = self._result()
            runner = BatchRunner(config, BatchControl(), RunnerCallbacks())
            with patch("site_capture.runner.locate_chrome", return_value=Path("chrome.exe")), patch(
                "site_capture.runner.ChromeSession", chrome
            ), patch("site_capture.runner.CdpConnection", return_value=cdp), patch(
                "site_capture.runner.GoogleSearchPage", return_value=page
            ), patch.object(runner, "_execute_one_with_retry", return_value=result):
                summary = runner.run()

            csv_path = config.output_root / "2026-07-17" / "results.csv"
            self.assertEqual(summary.succeeded, 1)
            self.assertEqual(csv_path.read_text(encoding="utf-8-sig").count("success"), 1)
            session.start.assert_called_once()

    def test_runner_records_failure_in_results_csv(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            session, cdp, page, chrome = self._browser_patches()
            config = self._config(directory)
            runner = BatchRunner(config, BatchControl(), RunnerCallbacks())
            with patch("site_capture.runner.locate_chrome", return_value=Path("chrome.exe")), patch(
                "site_capture.runner.ChromeSession", chrome
            ), patch("site_capture.runner.CdpConnection", return_value=cdp), patch(
                "site_capture.runner.GoogleSearchPage", return_value=page
            ), patch.object(
                runner,
                "_execute_one_with_retry",
                side_effect=CaptureError("capture failed"),
            ):
                summary = runner.run()

            csv_paths = list(config.output_root.rglob("results.csv"))
            self.assertEqual(summary.failed, 1)
            self.assertEqual(len(csv_paths), 1)
            self.assertIn("capture failed", csv_paths[0].read_text(encoding="utf-8-sig"))


if __name__ == "__main__":
    unittest.main()
