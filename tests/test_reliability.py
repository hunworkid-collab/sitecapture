from __future__ import annotations

import csv
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from queue import Queue
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from PySide6.QtCore import QLockFile
from PySide6.QtGui import QImage

from site_capture.capture import recover_interrupted_captures, save_capture, sha256_hex, validate_png
from site_capture.cdp import CdpConnection
from site_capture.cli import main
from site_capture.errors import BrowserDisconnectedError, CaptureError, RunCancelled
from site_capture.execution import BatchControl, BatchState, BatchSummary, RunnerCallbacks
from site_capture.google import GoogleSearchPage
from site_capture.manifest import ResultManifest
from site_capture.models import CaptureRect, CaptureResult, PageState, RunConfig
from site_capture.persistence import JobRepository
from site_capture.query import normalize_domains
from site_capture.runner import BatchRunner


class ReliabilityTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = RunConfig(
            ("one", "two"), ("example.com",), self.root, self.root / "profile",
            delay_between_jobs_seconds=0, search_mode="direct-url",
        )
        self.control = BatchControl()
        self.runner = BatchRunner(self.config, self.control)
        self.path = self.root / "capture.png"
        self.query = "site:example.com one"
        self.url = "https://www.google.com/search?" + urlencode({"q": self.query})
        self.result = CaptureResult(
            "one", "example.com", self.query, PageState.SEARCH_RESULTS,
            self.path, self.url, "2026-07-17T15:20:11+09:00",
            CaptureRect(0, 0, 400, 100, "#search"), 400, 100, "abc",
            self.path.with_suffix(".json"),
        )

    def test_delay_announces_pause_and_resume(self) -> None:
        paused = threading.Event()
        states = []

        def record(state, _message):
            states.append(state)
            if state == "paused":
                paused.set()

        self.runner.callbacks = RunnerCallbacks(state_changed=record)
        self.runner._set_state(BatchState.RUNNING, "")
        self.control.request_pause()
        worker = threading.Thread(target=self.runner._interruptible_sleep, args=(0.01,))
        worker.start()
        try:
            self.assertTrue(paused.wait(1))
        finally:
            self.control.request_resume()
            worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(states, ["running", "paused", "running"])

    def test_pause_does_not_consume_cdp_deadline(self) -> None:
        now = 100.0

        def resume(state, _message):
            nonlocal now
            if state == "paused":
                now += 90
                self.control.request_resume()

        self.runner.callbacks = RunnerCallbacks(state_changed=resume)
        cdp = CdpConnection("ws://test", checkpoint=self.runner._checkpoint, clock=self.control.active_time)
        cdp._ws = Mock()
        cdp._ws.send.side_effect = lambda _: self.control.request_pause()
        cdp._ws.recv.return_value = '{"id":1,"result":{"ok":true}}'
        with patch("site_capture.execution.time.monotonic", side_effect=lambda: now):
            self.assertTrue(cdp.call("Page.test", timeout=1)["ok"])

    def test_pause_callback_does_not_block_resume_or_stop_requests(self) -> None:
        for action in ("resume", "stop"):
            with self.subTest(action=action):
                control = BatchControl()
                entered, release, requested = (threading.Event() for _ in range(3))
                outcomes = Queue()

                def on_pause() -> None:
                    entered.set()
                    release.wait()

                def checkpoint() -> None:
                    try:
                        outcomes.put(control.checkpoint(on_pause))
                    except RunCancelled as exc:
                        outcomes.put(exc)

                def request() -> None:
                    (control.request_resume if action == "resume" else control.request_stop)()
                    requested.set()

                control.request_pause()
                worker = threading.Thread(target=checkpoint, daemon=True)
                requester = threading.Thread(target=request, daemon=True)
                worker.start()
                try:
                    self.assertTrue(entered.wait(2))
                    requester.start()
                    self.assertTrue(requested.wait(2), "control request blocked by pause callback")
                finally:
                    release.set()
                    if requester.ident is not None:
                        requester.join(2)
                    control.request_resume()
                    worker.join(2)
                outcome = outcomes.get(timeout=2)
                if action == "resume":
                    self.assertIs(outcome, True)
                else:
                    self.assertIsInstance(outcome, RunCancelled)

    def test_interactive_wait_resumes_to_prompt_and_keeps_confirmation_while_paused(self) -> None:
        states, outcomes = Queue(), Queue()
        page = Mock()
        page.page_state.return_value = PageState.SEARCH_RESULTS
        self.runner.callbacks = RunnerCallbacks(state_changed=lambda state, message: states.put((state, message)))

        def resolve() -> None:
            try:
                outcomes.put(self.runner._resolve_user_action(page, PageState.CAPTCHA_REQUIRED))
            except Exception as exc:
                outcomes.put(exc)

        worker = threading.Thread(target=resolve, daemon=True)
        worker.start()
        try:
            wait_state = states.get(timeout=2)
            self.assertEqual(wait_state[0], BatchState.USER_ACTION_REQUIRED.value)
            self.control.request_pause()
            self.assertEqual(states.get(timeout=2)[0], BatchState.PAUSED.value)
            self.control.request_resume()
            self.assertEqual(states.get(timeout=2), wait_state)
            page.wait_document_ready.assert_not_called()

            self.control.request_pause()
            self.assertEqual(states.get(timeout=2)[0], BatchState.PAUSED.value)
            self.assertTrue(self.control.confirm_user_action())
            self.assertFalse(self.control.confirm_user_action())
            page.wait_document_ready.assert_not_called()
            self.control.request_resume()
            self.assertEqual(states.get(timeout=2)[0], BatchState.RUNNING.value)
            self.assertEqual(outcomes.get(timeout=2), PageState.SEARCH_RESULTS)
            page.wait_document_ready.assert_called_once()
        finally:
            self.control.request_stop()
            worker.join(2)

    def test_stop_wins_over_confirmation_during_interactive_pause(self) -> None:
        paused = threading.Event()
        outcomes = Queue()
        self.runner.callbacks = RunnerCallbacks(
            state_changed=lambda state, _message: paused.set() if state == BatchState.PAUSED.value else None,
            user_action_required=lambda *_: self.control.request_pause(),
        )
        page = Mock()

        def resolve() -> None:
            try:
                outcomes.put(self.runner._resolve_user_action(page, PageState.CONSENT_REQUIRED))
            except Exception as exc:
                outcomes.put(exc)

        worker = threading.Thread(target=resolve, daemon=True)
        worker.start()
        try:
            self.assertTrue(paused.wait(2))
            self.assertTrue(self.control.confirm_user_action())
            self.control.request_stop()
            self.control.request_resume()
            self.assertIsInstance(outcomes.get(timeout=2), RunCancelled)
            self.assertFalse(self.control.user_action_pending)
            page.wait_document_ready.assert_not_called()
        finally:
            self.control.request_stop()
            worker.join(2)

    def test_restarted_browser_survives_job_failure(self) -> None:
        old, new = (Mock(), Mock(), Mock()), (Mock(), Mock(), Mock())
        with patch.object(self.runner, "_open_browser", side_effect=[old, new]), patch.object(
            self.runner, "_interruptible_sleep"
        ), patch.object(self.runner, "_execute_one_with_retry", side_effect=[
            BrowserDisconnectedError("disconnect"), CaptureError("first"), self.result,
        ]) as execute:
            summary = self.runner.run()
        self.assertEqual((summary.failed, summary.succeeded), (1, 1))
        self.assertIs(execute.call_args.args[0], new[2])
        for session, cdp, _ in (old, new):
            session.stop.assert_called_once()
            cdp.close.assert_called_once()

    def test_stop_during_browser_restart(self) -> None:
        with patch.object(self.runner, "_open_browser", side_effect=[
            (Mock(), Mock(), Mock()), RunCancelled("stop")
        ]), patch.object(self.runner, "_interruptible_sleep"), patch.object(
            self.runner, "_execute_one_with_retry", side_effect=BrowserDisconnectedError("lost")
        ):
            summary = self.runner.run()
        self.assertTrue(summary.stopped)
        self.assertEqual(summary.failed, 0)

    def test_both_url_and_visible_query_must_match(self) -> None:
        page = GoogleSearchPage(
            Mock(), viewport_width=900, viewport_height=700, timeout_seconds=1,
            stabilization_interval_seconds=0.01, stabilization_required_count=2,
        )
        snapshot = dict(href=self.url, query=self.query, state="search_results")
        page.cdp.evaluate.return_value = snapshot
        self.assertEqual(page.verified_result(self.query), (PageState.SEARCH_RESULTS, self.url))
        for change in [
            dict(href=self.url.replace("google.com", "google.com.example.org")),
            dict(href=self.url.replace("/search?", "/images?")),
            dict(href=self.url.replace("google.com", "google.com:444")),
            dict(href=self.url.replace("one", "two")), dict(href=self.url + "&q=other"),
            dict(query=""), dict(query="site:example.com two"), dict(state="captcha_required"),
        ]:
            with self.subTest(change=change), self.assertRaises(CaptureError):
                page.cdp.evaluate.return_value = snapshot | change
                page.verified_result(self.query)

    def test_changed_result_after_screenshot_is_discarded(self) -> None:
        page = Mock()
        page.wait_for_terminal_state.return_value = PageState.SEARCH_RESULTS
        page.verified_result.side_effect = [
            (PageState.SEARCH_RESULTS, self.url), (PageState.NO_RESULTS, self.url)
        ]
        with patch("site_capture.runner.capture_png") as capture, self.assertRaisesRegex(CaptureError, "변경"):
            self.runner._execute_one(page, Mock(), "one", "example.com", self.query)
        capture.assert_called_once()
        self.assertFalse(list(self.root.rglob("*.png")))

    def test_capture_compares_search_conditions_and_ignores_tracking_and_parameter_order(self) -> None:
        cdp = Mock()
        page = GoogleSearchPage(
            cdp, viewport_width=900, viewport_height=700, timeout_seconds=1,
            stabilization_interval_seconds=0.01, stabilization_required_count=2,
        )
        base = self.url + "&hl=ko&tbs=qdr:d&tbm=nws&unknown=one&unknown=two&ei=old"
        same = self.url.replace("?", "?tbm=nws&ved=abc&") + (
            "&tbs=qdr%3Ad&unknown=one&hl=ko&unknown=two&ei=new&utm_source=test&start=0"
        )
        changes = [
            base + "&start=10",
            base.replace("tbm=nws", "tbm=isch"),
            base.replace("qdr:d", "qdr:w"),
            base.replace("hl=ko", "hl=en"),
            base.replace("unknown=one&unknown=two", "unknown=two&unknown=one"),
            base.replace("www.google.com", "google.co.kr"),
        ]
        with patch.object(page, "search_direct_url"), patch.object(
            page, "wait_for_terminal_state", return_value=PageState.SEARCH_RESULTS
        ), patch.object(page, "stable_main_rect", return_value=self.result.rect), patch(
            "site_capture.runner.capture_png", return_value=b"png"
        ), patch("site_capture.runner.validate_png", return_value=(400, 100)), patch(
            "site_capture.runner.save_capture"
        ) as save:
            for final_url in [same, *changes]:
                with self.subTest(final_url=final_url):
                    snapshots = [
                        dict(href=url, query=self.query, state="search_results")
                        for url in (base, final_url)
                    ]
                    cdp.evaluate.side_effect = snapshots
                    if final_url == same:
                        result = self.runner._execute_one(page, cdp, "one", "example.com", self.query)
                        self.assertEqual(result.search_url, base)
                    else:
                        with self.assertRaisesRegex(CaptureError, "변경"):
                            self.runner._execute_one(page, cdp, "one", "example.com", self.query)
            save.assert_called_once()

    def test_valid_png_and_metadata(self) -> None:
        image = QImage(400, 100, QImage.Format.Format_RGB32)
        image.fill(0)
        source = self.root / "source.png"
        self.assertTrue(image.save(str(source)))
        png = source.read_bytes()
        self.assertEqual(validate_png(png), (400, 100))
        with self.assertRaises(CaptureError):
            validate_png(png[:-1])
        with self.assertRaises(CaptureError):
            validate_png(png[:33] + png[-12:])
        save_capture(replace(self.result, sha256=sha256_hex(png)), png, overwrite=False)
        metadata = json.loads(self.path.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["sha256"], sha256_hex(self.path.read_bytes()))
        self.assertEqual(metadata["query"], self.query)

    def test_overwrite_keeps_distinct_evidence_for_collisions(self) -> None:
        for metadata in (True, False):
            with self.subTest(metadata=metadata):
                config = replace(
                    self.config, output_root=self.root / str(metadata), overwrite=True,
                    write_metadata=metadata, keywords=("a/b", "a:b", "a_b", "A_B"),
                )
                runner = BatchRunner(config, BatchControl())
                page = Mock()
                page.wait_for_terminal_state.return_value = PageState.SEARCH_RESULTS
                page.stable_main_rect.return_value = self.result.rect
                page.verified_result.side_effect = lambda query: (
                    PageState.SEARCH_RESULTS, "https://www.google.com/search?" + urlencode({"q": query})
                )
                images = [keyword.encode() for keyword in config.keywords]
                with patch.object(runner, "_open_browser", return_value=(Mock(), Mock(), page)), patch(
                    "site_capture.runner.capture_png", side_effect=images
                ), patch("site_capture.runner.validate_png", return_value=(400, 100)):
                    summary = runner.run()
                self.assertEqual(summary.succeeded, 4)
                self.assertEqual(len({str(r.path).casefold() for r in summary.results}), 4)
                for result in summary.results:
                    self.assertEqual(result.path.read_bytes(), result.keyword.encode())
                    if metadata:
                        self.assertEqual(json.loads(result.metadata_path.read_bytes())["keyword"], result.keyword)
                with patch("site_capture.runner.capture_png", return_value=b"new"), patch(
                    "site_capture.runner.validate_png", return_value=(400, 100)
                ):
                    other = BatchRunner(config, BatchControl())
                    repeated = other._execute_one(page, Mock(), "a:b", "example.com", "site:example.com a:b")
                    exact = other._execute_one(page, Mock(), "a/b", "example.com", 'site:example.com "a/b"')
                self.assertEqual(repeated.path, summary.results[1].path)
                self.assertNotEqual(exact.path, summary.results[0].path)
                self.assertEqual(summary.results[0].path.read_bytes(), b"a/b")

    def test_late_challenge_rechecks_rect_and_discards_unverified_image(self) -> None:
        normal = dict(state="search_results", query=self.query, href=self.url)
        for after, state in [(False, "captcha_required"), (True, "consent_required")]:
            with self.subTest(after=after):
                page = GoogleSearchPage(
                    Mock(), viewport_width=900, viewport_height=700, timeout_seconds=1,
                    stabilization_interval_seconds=0.01, stabilization_required_count=2,
                )
                prompt = Mock(side_effect=lambda *_: self.control.confirm_user_action())
                self.runner.callbacks = RunnerCallbacks(user_action_required=prompt)
                challenge = dict(state=state, href="https://www.google.com/sorry/")
                snapshots = ([normal] if after else []) + [challenge, normal, normal, normal]
                with patch.object(page, "search_direct_url") as navigate, patch.object(
                    page, "wait_for_terminal_state", return_value=PageState.SEARCH_RESULTS
                ), patch.object(page, "wait_document_ready"), patch.object(
                    page, "stable_main_rect", side_effect=[self.result.rect, replace(self.result.rect, height=200)]
                ) as measure, patch.object(page, "inspect_state", side_effect=snapshots), patch(
                    "site_capture.runner.capture_png", side_effect=[b"discard", b"valid"] if after else [b"valid"]
                ), patch("site_capture.runner.validate_png", return_value=(400, 200)), patch.object(
                    self.runner, "_reset_page_for_retry"
                ) as reset:
                    result = self.runner._execute_one_with_retry(page, Mock(), "one", "example.com", self.query)
                self.assertEqual(prompt.call_args.args[0], state)
                self.assertEqual(measure.call_count, 2)
                self.assertEqual(result.rect.height, 200)
                self.assertEqual(result.path.read_bytes(), b"valid")
                navigate.assert_called_once()
                reset.assert_not_called()

    def test_retry_preserves_failure_until_browser_starts_and_counts_it_once(self) -> None:
        repo = JobRepository(self.root / "jobs.db")
        run = repo.create_run(self.config)
        job = repo.pending_jobs(run)[0]
        repo.mark_job_failed(job.id, ValueError("original"))
        runner = BatchRunner(
            self.config, self.control, repository=repo, run_id=run, selected_job_ids=repo.failed_job_ids(run)
        )
        with patch.object(runner, "_open_browser", side_effect=CaptureError("startup")), self.assertRaises(CaptureError):
            runner.run()
        self.assertEqual(repo.job_display_rows(run)[0], (1, "failed", "", "original"))
        with patch.object(runner, "_open_browser", return_value=(Mock(), Mock(), Mock())), patch.object(
            runner, "_execute_one_with_retry", return_value=self.result
        ) as execute:
            summary = runner.run()
        execute.assert_called_once()
        self.assertEqual((summary.succeeded, summary.failed, summary.completed, summary.remaining), (1, 0, 1, 1))
        self.assertEqual(repo.run_counts(run), (2, 1, 1, 0))
        self.assertEqual(repo.pending_csv_roots(), [])

    def test_interruption_between_db_commit_and_csv_ack_recovers_once(self) -> None:
        for failure in (False, True):
            for after_write in (False, True):
                with self.subTest(failure=failure, after_write=after_write):
                    root = self.root / f"{failure}-{after_write}"
                    config = replace(self.config, keywords=("one",), output_root=root)
                    repo = JobRepository(root / "jobs.db")
                    run = repo.create_run(config)
                    runner = BatchRunner(config, BatchControl(), repository=repo, run_id=run)
                    target = repo if after_write else ResultManifest
                    method = "confirm_csv" if after_write else "append_row"
                    with patch.object(runner, "_open_browser", return_value=(Mock(), Mock(), Mock())), patch.object(
                        runner, "_execute_one_with_retry", return_value=self.result,
                        side_effect=CaptureError("failure") if failure else None,
                    ), patch.object(target, method, side_effect=SystemExit(73)), self.assertRaises(SystemExit):
                        runner.run()
                    reopened = JobRepository(repo.db_path)
                    reopened.recover_interrupted_runs()
                    self.assertIsNone(reopened.latest_resumable_run_id())
                    self.assertEqual(len(reopened.pending_csv(root)), 1)
                    report = ResultManifest(root).retry_pending(reopened)
                    self.assertEqual(report.failed, 0)
                    self.assertEqual((report.recovered, report.duplicates), (0, 1) if after_write else (1, 0))
                    self.assertEqual(reopened.pending_csv_roots(), [])
                    self.assertEqual(ResultManifest(root).retry_pending(reopened).recovered, 0)
                    with next(root.glob("*/results.csv")).open(encoding="utf-8-sig", newline="") as file:
                        rows = list(csv.DictReader(file))
                    self.assertEqual([row["status"] for row in rows], ["failed" if failure else "success"])

    def test_json_write_failure_does_not_leave_png(self) -> None:
        with patch("site_capture.capture.atomic_write_json", side_effect=OSError), self.assertRaises(OSError):
            save_capture(self.result, b"new", overwrite=False)
        self.assertFalse(list(self.root.iterdir()))

    def test_png_replace_failure_rolls_back_both_files(self) -> None:
        save_capture(self.result, b"old", overwrite=False)
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        original = os.replace

        def fail_png(source, destination):
            if destination == self.path:
                raise PermissionError("locked")
            original(source, destination)

        with patch("site_capture.capture.os.replace", side_effect=fail_png), self.assertRaises(PermissionError):
            save_capture(replace(self.result, sha256="new"), b"new", overwrite=True)
        self.assertEqual({p.name: p.read_bytes() for p in self.root.iterdir()}, before)

    def test_restart_recovers_capture_pair_after_process_exit(self) -> None:
        child = """
import os
import sys
from pathlib import Path
from unittest.mock import patch
from site_capture.capture import save_capture, sha256_hex
from site_capture.models import CaptureRect, CaptureResult, PageState

path = Path(sys.argv[1])
phase = sys.argv[2]
result = CaptureResult(
    "one", "example.com", "site:example.com one", PageState.SEARCH_RESULTS,
    path, "https://www.google.com/search?q=one", "2026-07-17T15:20:11+09:00",
    CaptureRect(0, 0, 400, 100, "#search"), 400, 100, sha256_hex(b"new"),
    path.with_suffix(".json"),
)
replace = os.replace

def exit_during_replace(source, target):
    if target == path and phase == "before":
        os._exit(73)
    replace(source, target)
    if target == path:
        os._exit(73)

with patch("site_capture.capture.os.replace", side_effect=exit_during_replace):
    save_capture(result, b"new", overwrite=True)
"""
        for name, old, phase in [
            ("old-pair", "pair", "before"), ("old-png", "png", "before"),
            ("no-original", None, "before"), ("committed", "pair", "after"),
        ]:
            with self.subTest(name=name):
                root = self.root / name
                path = root / "2026-07-17" / "example.com" / "2026-07-17_one.png"
                metadata = path.with_suffix(".json")
                original = replace(
                    self.result, path=path, metadata_path=metadata if old == "pair" else None,
                    sha256=sha256_hex(b"old"),
                )
                if old:
                    save_capture(original, b"old", overwrite=False)
                before = metadata.read_bytes() if old == "pair" else None
                completed = subprocess.run(
                    [sys.executable, "-c", child, str(path), phase],
                    cwd=Path(__file__).resolve().parents[1], timeout=10, capture_output=True,
                )
                self.assertEqual(completed.returncode, 73, completed.stderr.decode())
                self.assertEqual(json.loads(metadata.read_bytes())["sha256"], sha256_hex(b"new"))

                lock = QLockFile(str(path.with_suffix(".lock")))
                self.assertTrue(lock.tryLock(0), "dead process left an unrecoverable lock")
                try:
                    self.assertEqual(list(recover_interrupted_captures(root)), [])
                    with self.assertRaisesRegex(OSError, "저장 중"):
                        save_capture(original, b"other", overwrite=True)
                finally:
                    lock.unlock()

                # A new batch recovers its output directory before opening Chrome.
                config = replace(self.config, keywords=(), output_root=root)
                logs: list[str] = []
                runner = BatchRunner(config, BatchControl(), RunnerCallbacks(log=logs.append))
                with patch.object(runner, "_open_browser", return_value=(Mock(), Mock(), Mock())):
                    runner.run()
                self.assertTrue(any("중단된 캡처 저장 정리" in message for message in logs))
                self.assertEqual(list(recover_interrupted_captures(root)), [])
                self.assertFalse(list(root.rglob("*.capture-txn")))

                if phase == "after":
                    self.assertEqual(path.read_bytes(), b"new")
                    self.assertEqual(json.loads(metadata.read_bytes())["sha256"], sha256_hex(b"new"))
                else:
                    self.assertEqual(path.read_bytes() if path.exists() else None, b"old" if old else None)
                    self.assertEqual(metadata.read_bytes() if metadata.exists() else None, before)

    def test_failed_migration_rolls_back_ddl_and_data(self) -> None:
        db = self.root / "jobs.db"
        repo = JobRepository(db)
        run_id = repo.create_run(self.config)
        with sqlite3.connect(db) as connection:
            connection.execute("ALTER TABLE jobs ADD COLUMN retryable INTEGER")
            connection.execute("CREATE TABLE events (id INTEGER)")
        with patch("site_capture.persistence.repository.JOBS_TABLE_SQL", "INVALID SQL"):
            with self.assertRaises(sqlite3.Error):
                JobRepository(db)
        self.assertEqual(len(repo.pending_jobs(run_id)), 2)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM jobs WHERE retryable IS NULL").fetchone()[0], 2)
        connection.close()
        self.assertEqual(len(JobRepository(db).pending_jobs(run_id)), 2)

    def test_v2_upgrade_and_outbox_failure_roll_back_job_and_counts_together(self) -> None:
        db = self.root / "jobs.db"
        repo = JobRepository(db)
        run = repo.create_run(self.config)
        job = repo.pending_jobs(run)[0]
        repo.mark_job_running(job.id)
        with sqlite3.connect(db) as connection:
            connection.execute("DROP TABLE csv_outbox")
            connection.execute("UPDATE app_meta SET value = '2' WHERE key = 'schema_version'")
        connection.close()
        repo = JobRepository(db)
        self.assertEqual(repo.pending_csv_roots(), [])
        with sqlite3.connect(db) as connection:
            connection.execute(
                "CREATE TRIGGER reject_csv BEFORE INSERT ON csv_outbox "
                "BEGIN SELECT RAISE(ABORT, 'queue unavailable'); END;"
            )
        connection.close()
        with self.assertRaises(sqlite3.IntegrityError):
            repo.mark_job_success(job.id, self.result, csv_row={"sequence": 1})
        self.assertEqual(repo.job_display_rows(run)[0][1], "running")
        self.assertEqual(repo.run_counts(run), (2, 0, 0, 0))

    def test_previous_partial_migration_recovers_rows(self) -> None:
        db = self.root / "jobs.db"
        repo = JobRepository(db)
        run_id = repo.create_run(self.config)
        with sqlite3.connect(db) as connection:
            connection.execute("ALTER TABLE jobs RENAME TO jobs_v1")
            connection.execute("CREATE TABLE jobs AS SELECT * FROM jobs_v1 WHERE 0")
        connection.close()
        self.assertEqual(len(JobRepository(db).pending_jobs(run_id)), 2)

    def test_incremental_counts_handle_repeated_updates(self) -> None:
        repo = JobRepository(self.root / "jobs.db")
        run_id = repo.create_run(self.config)
        job = repo.pending_jobs(run_id)[0]
        with patch.object(repo, "_refresh_counts", side_effect=AssertionError("full scan")):
            repo.mark_job_success(job.id, self.result)
            repo.mark_job_success(job.id, self.result)
            self.assertEqual(repo.run_counts(run_id), (2, 1, 1, 0))
            repo.mark_job_failed(job.id, ValueError("failed"))
            self.assertEqual(repo.run_counts(run_id), (2, 1, 0, 1))
            repo.reset_job_pending(job.id)
            self.assertEqual(repo.run_counts(run_id), (2, 0, 0, 0))

    def test_locked_csv_can_be_replayed_once(self) -> None:
        with patch.object(ResultManifest, "_append_row", side_effect=PermissionError("locked")), patch.object(
            self.runner, "_open_browser", return_value=(Mock(), Mock(), Mock())
        ), patch.object(self.runner, "_execute_one_with_retry", side_effect=[self.result, CaptureError("error")]):
            summary = self.runner.run()
        self.assertEqual((summary.csv_failures, summary.succeeded, summary.failed), (2, 1, 1))
        self.assertEqual(len(list(self.root.glob("*/.csv-pending/*.json"))), 2)
        self.assertEqual(main(["--retry-csv", "--output-dir", str(self.root)]), 0)
        recovered = ResultManifest(self.root).retry_pending()
        self.assertEqual((recovered.recovered, recovered.duplicates, recovered.failed), (0, 0, 0))
        rows = []
        for path in self.root.glob("*/results.csv"):
            with path.open(encoding="utf-8-sig", newline="") as file:
                rows.extend(csv.DictReader(file))
        self.assertCountEqual([row["status"] for row in rows], ["success", "failed"])

    def test_cli_reports_incomplete_csv(self) -> None:
        with patch("site_capture.cli.BatchRunner.run", return_value=BatchSummary(total=1, csv_failures=1)):
            self.assertEqual(main(["--keyword", "test", "--domain", "example.com"]), 2)

    def test_domain_labels_and_idna(self) -> None:
        for domain in ["a_b.com", "-a.com", "a-.com", "a@b.com", "a" * 64 + ".com", "example"]:
            with self.subTest(domain=domain), self.assertRaises(ValueError):
                normalize_domains([domain])
        domain = "한글.한국"
        self.assertEqual(normalize_domains([domain, domain.encode("idna").decode()]), (domain,))

    def test_headless_captcha_is_not_retried(self) -> None:
        self.runner.config = replace(self.config, headless=True)
        page = Mock()
        page.wait_for_terminal_state.return_value = PageState.CAPTCHA_REQUIRED
        with patch.object(self.runner, "_interruptible_sleep") as sleep, self.assertRaisesRegex(
            CaptureError, "captcha_required"
        ):
            self.runner._execute_one_with_retry(page, Mock(), "one", "example.com", self.query)
        sleep.assert_not_called()
        page.search_direct_url.assert_called_once()
        self.assertFalse(list(self.root.rglob("*.png")))

    def test_metadata_disabled_preserves_older_pair(self) -> None:
        from datetime import datetime
        from site_capture.paths import build_output_path

        options = dict(
            captured_at=datetime.fromisoformat(self.result.captured_at),
            keyword="one", domain="example.com", overwrite=True,
        )
        base = build_output_path(self.root, **options)
        base.parent.mkdir(parents=True)
        base.write_bytes(b"old")
        base.with_suffix(".json").write_text("{}")
        alternate = build_output_path(self.root, **options, write_metadata=False)
        save_capture(replace(self.result, path=alternate, metadata_path=None), b"new", overwrite=True)
        self.assertNotEqual(base, alternate)
        self.assertEqual(base.read_bytes(), b"old")
        self.assertEqual(alternate.read_bytes(), b"new")
        self.assertFalse(alternate.with_suffix(".json").exists())

    def test_migrate_skipped_existing_without_claiming_new_capture(self) -> None:
        db = self.root / "jobs.db"
        repo = JobRepository(db)
        run_id = repo.create_run(self.config)
        with sqlite3.connect(db) as connection:
            connection.execute("ALTER TABLE jobs ADD COLUMN attempts INTEGER")
            connection.execute("PRAGMA ignore_check_constraints=ON")
            connection.execute("UPDATE jobs SET status='skipped_existing' WHERE sequence=1")
        connection.close()
        repo = JobRepository(db)
        self.assertEqual(repo.run_counts(run_id), (2, 1, 0, 0))
        self.assertEqual(repo.pending_job_count(run_id), 1)
        self.assertEqual(repo.job_display_rows(run_id)[0][1], "cancelled")
