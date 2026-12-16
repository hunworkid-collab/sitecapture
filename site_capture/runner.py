from __future__ import annotations

import time
import traceback
from datetime import datetime

from .capture import capture_png, recover_interrupted_captures, save_capture, sha256_hex, validate_png
from .cdp import CdpConnection
from .chrome import ChromeSession, locate_chrome
from .errors import (
    BrowserDisconnectedError,
    BrowserRecoveryError,
    CaptureError,
    RunCancelled,
    UserActionRequiredError,
)
from .execution import BatchControl, BatchState, BatchSummary, JobStatus, JobUpdate, RunnerCallbacks
from .google import GoogleSearchPage, search_url_identity
from .manifest import ResultManifest
from .models import CaptureRect, CaptureResult, PageState, RunConfig
from .paths import build_output_path
from .persistence import JobRepository, RunStatus, StoredJob
from .persistence.models import StoredJobStatus
from .query import build_search_jobs


class BatchRunner:
    def __init__(
        self,
        config: RunConfig,
        control: BatchControl,
        callbacks: RunnerCallbacks | None = None,
        repository: JobRepository | None = None,
        run_id: str | None = None,
        selected_job_ids: frozenset[str] | None = None,
    ) -> None:
        self.config = config
        self.control = control
        self.callbacks = callbacks or RunnerCallbacks()
        self.repository = repository
        self.run_id = run_id
        self.selected_job_ids = selected_job_ids
        self._current_state = BatchState.IDLE
        self._saved_paths: set[str] = set()
        self._browser: tuple[ChromeSession, CdpConnection, GoogleSearchPage] | None = None

    def run(self) -> BatchSummary:
        work_items: list[tuple[int, str, str, str, StoredJob | None]] = []
        self._saved_paths.clear()

        if self.repository is not None and self.run_id is not None:
            if self.config.overwrite:
                self._saved_paths.update(
                    path.casefold()
                    for _, _, path, _ in self.repository.job_display_rows(self.run_id) if path
                )
            total, completed, succeeded, failed = self.repository.run_counts(self.run_id)
            summary = BatchSummary(
                total=total,
                completed=completed,
                succeeded=succeeded,
                failed=failed,
            )
            pending_jobs = self.repository.pending_jobs(
                self.run_id, include_failed=self.selected_job_ids is not None
            )
            if self.selected_job_ids is not None:
                pending_jobs = [
                    job for job in pending_jobs if job.id in self.selected_job_ids
                ]
                # 진행률에서는 재시도 대상을 빼되 DB의 오류는 각 항목이 시작될 때까지 보존한다.
                retry_count = sum(job.status == StoredJobStatus.FAILED for job in pending_jobs)
                summary.completed -= retry_count
                summary.failed -= retry_count
            for job in pending_jobs:
                work_items.append((job.sequence, job.keyword_original, job.domain, job.query, job))
        else:
            jobs = build_search_jobs(self.config)
            summary = BatchSummary(total=len(jobs))
            work_items.extend(
                (job.sequence, job.keyword_normalized, job.domain, job.query, None)
                for job in jobs
            )

        manifest = ResultManifest(self.config.output_root)

        try:
            self._set_state(BatchState.PREPARING, "Chrome 실행을 준비합니다.")
            for message in recover_interrupted_captures(self.config.output_root):
                self.callbacks.log(message)
            self._browser = self._open_browser()
            self._set_state(BatchState.RUNNING, "검색 작업을 시작합니다.")
            self._emit_progress(summary)

            for position, item in enumerate(work_items):
                sequence, keyword, domain, query, stored_job = item
                self._checkpoint()
                if position > 0 and self.config.delay_between_jobs_seconds > 0:
                    self._interruptible_sleep(self.config.delay_between_jobs_seconds)

                try:
                    result = self._run_one_job(
                        sequence,
                        summary.total,
                        keyword,
                        domain,
                        query,
                        stored_job,
                    )
                except RunCancelled:
                    if stored_job is not None and self.repository is not None:
                        self.repository.reset_job_pending(stored_job.id)
                    self.callbacks.job_changed(
                        JobUpdate(sequence, summary.total, keyword, domain, query, JobStatus.CANCELLED, "사용자 중단")
                    )
                    raise
                except BrowserRecoveryError as exc:
                    self._record_failed_job(
                        manifest,
                        summary,
                        sequence,
                        keyword,
                        domain,
                        query,
                        stored_job,
                        exc,
                    )
                    if self.repository is not None and self.run_id is not None:
                        self._refresh_summary(summary)
                        summary.remaining = self.repository.pending_job_count(
                            self.run_id
                        )
                    self._set_state(BatchState.FAILED, str(exc))
                    return summary
                except Exception as exc:
                    self._record_failed_job(
                        manifest,
                        summary,
                        sequence,
                        keyword,
                        domain,
                        query,
                        stored_job,
                        exc,
                    )
                    continue

                self._record_successful_job(
                    manifest,
                    summary,
                    sequence,
                    keyword,
                    domain,
                    query,
                    stored_job,
                    result,
                )

            completion_message = f"완료: 성공 {summary.succeeded}, 실패 {summary.failed}"
            if summary.csv_failures:
                completion_message += f", CSV 기록 실패 {summary.csv_failures}건"
            if self.repository is not None and self.run_id is not None:
                summary.remaining = self.repository.finalize_run(
                    self.run_id,
                    completion_message,
                )
            if summary.remaining:
                completion_message += f", 미실행 {summary.remaining}건 보존"
            self._set_state(
                BatchState.COMPLETED,
                completion_message,
                persist=False,
            )
            return summary
        except RunCancelled:
            summary.stopped = True
            if self.repository is not None and self.run_id is not None:
                self.repository.finish_run(self.run_id, stopped=True)
                self._refresh_summary(summary)
            summary.cancelled = max(0, summary.total - summary.completed)
            self._set_state(BatchState.STOPPED, f"중단됨: {summary.completed}/{summary.total}")
            return summary
        except Exception as exc:
            if self.repository is not None and self.run_id is not None:
                self.repository.set_run_status(self.run_id, RunStatus.FAILED, str(exc))
            self._set_state(BatchState.FAILED, str(exc))
            raise
        finally:
            self._close_browser()

    def _refresh_summary(self, summary: BatchSummary) -> None:
        assert self.repository is not None and self.run_id is not None
        summary.total, summary.completed, summary.succeeded, summary.failed = self.repository.run_counts(self.run_id)

    def _run_one_job(
        self,
        sequence: int,
        total: int,
        keyword: str,
        domain: str,
        query: str,
        stored_job: StoredJob | None,
    ) -> CaptureResult:
        self.callbacks.job_changed(
            JobUpdate(sequence, total, keyword, domain, query, JobStatus.RUNNING, "검색 중")
        )
        self.callbacks.log(f"[{sequence}/{total}] 검색 시작: {query}")
        if stored_job is not None and self.repository is not None:
            self.repository.mark_job_running(stored_job.id)

        browser_restart_used = False
        while True:
            try:
                assert self._browser is not None
                _, cdp, page = self._browser
                return self._execute_one_with_retry(
                    page,
                    cdp,
                    keyword,
                    domain,
                    query,
                    max_attempts=stored_job.max_attempts if stored_job is not None else self.config.max_attempts,
                )
            except BrowserDisconnectedError as exc:
                if browser_restart_used:
                    raise BrowserRecoveryError("Chrome 재실행 후 다시 연결이 끊겼습니다.") from exc
                browser_restart_used = True
                self.callbacks.log(f"Chrome/CDP 연결이 종료되었습니다: {exc}")
                self.callbacks.log("Chrome을 다시 실행하고 현재 작업을 한 번 재시도합니다.")
                self._close_browser(force=True)
                self._interruptible_sleep(1.0)
                try:
                    self._browser = self._open_browser()
                except RunCancelled:
                    raise
                except (KeyError, OSError, CaptureError) as exc:
                    raise BrowserRecoveryError(
                        "Chrome/CDP 재실행에 실패했습니다. 남은 작업을 중단합니다.",
                        method="browser-restart",
                    ) from exc

    def _write_csv(
        self, manifest: ResultManifest, summary: BatchSummary,
        row: dict[str, str | int], record_id: str | None,
    ) -> None:
        try:
            csv_path = manifest.append_row(row, record_id)
            if record_id is not None and self.repository is not None:
                self.repository.confirm_csv(record_id)
            self.callbacks.log(f"결과 CSV 기록: {csv_path}")
        except Exception as csv_error:
            summary.csv_failures += 1
            self.callbacks.log(f"results.csv 기록 실패: {csv_error}")

    def _record_successful_job(
        self,
        manifest: ResultManifest,
        summary: BatchSummary,
        sequence: int,
        keyword: str,
        domain: str,
        query: str,
        stored_job: StoredJob | None,
        result: CaptureResult,
    ) -> None:
        row = manifest.success_row(
            sequence=sequence, keyword=keyword, domain=domain, query=query, result=result
        )
        record_id = None
        if stored_job is not None and self.repository is not None:
            record_id = self.repository.mark_job_success(stored_job.id, result, csv_row=row)
        self._write_csv(manifest, summary, row, record_id)
        summary.completed += 1
        summary.succeeded += 1
        summary.results.append(result)
        self.callbacks.job_changed(
            JobUpdate(
                sequence,
                summary.total,
                keyword,
                domain,
                query,
                JobStatus.SUCCESS,
                f"{result.png_width}×{result.png_height}",
                result.path,
                result.state.value,
            )
        )
        self.callbacks.log(f"[{sequence}/{summary.total}] 저장 완료: {result.path}")
        self._emit_progress(summary)

    def _record_failed_job(
        self,
        manifest: ResultManifest,
        summary: BatchSummary,
        sequence: int,
        keyword: str,
        domain: str,
        query: str,
        stored_job: StoredJob | None,
        error: Exception,
    ) -> None:
        row = manifest.failure_row(
            sequence=sequence, keyword=keyword, domain=domain, query=query, error=error
        )
        record_id = None
        if stored_job is not None and self.repository is not None:
            record_id = self.repository.mark_job_failed(stored_job.id, error, csv_row=row)
        self._write_csv(manifest, summary, row, record_id)
        summary.completed += 1
        summary.failed += 1
        message = str(error)
        summary.errors.append(f"{query}: {message}")
        self.callbacks.job_changed(
            JobUpdate(sequence, summary.total, keyword, domain, query, JobStatus.FAILED, message)
        )
        self.callbacks.log(
            "\n".join(
                (
                    f"[{sequence}/{summary.total}] 작업 실패",
                    f"  키워드: {keyword}",
                    f"  도메인: {domain}",
                    f"  검색식: {query}",
                    f"  예외: {type(error).__name__}: {message}",
                    "  전체 예외 추적:",
                    traceback.format_exc().rstrip(),
                )
            )
        )
        self._emit_progress(summary)

    def _open_browser(
        self,
    ) -> tuple[ChromeSession, CdpConnection, GoogleSearchPage]:
        self._checkpoint()
        executable = locate_chrome(self.config.chrome_path)
        session = ChromeSession(
            executable=executable,
            profile_dir=self.config.profile_dir,
            width=self.config.viewport_width,
            height=self.config.viewport_height,
            headless=self.config.headless,
        )
        cdp: CdpConnection | None = None

        try:
            self.callbacks.log(f"Chrome: {executable}")
            session.start(timeout=min(max(self.config.timeout_seconds, 10.0), 60.0))
            self._checkpoint()
            target = session.get_page_target()
            websocket_url = target.get("webSocketDebuggerUrl")
            if not websocket_url:
                raise CaptureError("Chrome 페이지 Target의 WebSocket 주소가 없습니다.")

            cdp = CdpConnection(
                str(websocket_url),
                default_timeout=self.config.timeout_seconds,
                checkpoint=self._checkpoint,
                clock=self.control.active_time,
            )
            cdp.connect()
            page = GoogleSearchPage(
                cdp,
                viewport_width=self.config.viewport_width,
                viewport_height=self.config.viewport_height,
                timeout_seconds=self.config.timeout_seconds,
                stabilization_interval_seconds=self.config.stabilization_interval_seconds,
                stabilization_required_count=self.config.stabilization_required_count,
                checkpoint=self._checkpoint,
                clock=self.control.active_time,
            )
            page.initialize()
            self.callbacks.log("Chrome/CDP 연결 완료")
            return session, cdp, page
        except Exception:
            if cdp is not None:
                cdp.close()
            session.stop()
            raise

    def _execute_one_with_retry(
        self,
        page: GoogleSearchPage,
        cdp: CdpConnection,
        keyword: str,
        domain: str,
        query: str,
        *,
        max_attempts: int | None = None,
    ) -> CaptureResult:
        retry_limit = self.config.max_attempts if max_attempts is None else max_attempts

        for attempt in range(1, retry_limit + 1):
            self._checkpoint()

            try:
                return self._execute_one(page, cdp, keyword, domain, query)
            except (RunCancelled, BrowserDisconnectedError, UserActionRequiredError):
                raise
            except CaptureError as exc:
                if attempt >= retry_limit:
                    raise

                self.callbacks.log(f"검색 실패: {exc}")
                self.callbacks.log("페이지를 정리한 뒤 같은 검색을 한 번 다시 실행합니다.")
                self._reset_page_for_retry(cdp)
                self._interruptible_sleep(2.0)

        raise CaptureError(f"검색 재시도 실패: {query}")

    def _reset_page_for_retry(self, cdp: CdpConnection) -> None:
        try:
            cdp.call("Page.stopLoading", timeout=3.0)
        except Exception:
            pass

        try:
            cdp.call(
                "Page.reload",
                {"ignoreCache": True},
                timeout=min(self.config.timeout_seconds, 10.0),
            )
        except Exception:
            pass

    def _execute_one(
        self,
        page: GoogleSearchPage,
        cdp: CdpConnection,
        keyword: str,
        domain: str,
        query: str,
    ) -> CaptureResult:
        self._checkpoint()
        if self.config.search_mode == "search-box":
            page.open_google_home()
            state = self._resolve_user_action(page, page.page_state())
            if state == PageState.NETWORK_ERROR:
                raise CaptureError("Google 홈을 불러오지 못했습니다.")
            page.submit_search_box(query)
        else:
            page.search_direct_url(query)

        state = self._resolve_user_action(page, page.wait_for_terminal_state())
        if state == PageState.NETWORK_ERROR:
            raise CaptureError("Google 검색 결과 페이지에 네트워크 오류가 있습니다.")
        if state not in {PageState.SEARCH_RESULTS, PageState.NO_RESULTS}:
            raise CaptureError(f"예상하지 못한 페이지 상태: {state.value}")

        self._checkpoint()
        rect, state, search_url, png = self._capture_verified(page, cdp, query)
        png_width, png_height = validate_png(png)
        digest = sha256_hex(png)
        captured_at = datetime.now().astimezone()
        destination = build_output_path(
            self.config.output_root,
            captured_at=captured_at,
            domain=domain,
            keyword=keyword,
            overwrite=self.config.overwrite,
            write_metadata=self.config.write_metadata,
            query=query,
            reserved=self._saved_paths,
        )
        self._checkpoint()
        metadata_path = destination.with_suffix(".json") if self.config.write_metadata else None
        result = CaptureResult(
            keyword=keyword,
            domain=domain,
            query=query,
            state=state,
            path=destination,
            search_url=search_url,
            captured_at=captured_at.isoformat(timespec="seconds"),
            rect=rect,
            png_width=png_width,
            png_height=png_height,
            sha256=digest,
            metadata_path=metadata_path,
        )
        save_capture(result, png, overwrite=self.config.overwrite)
        self._saved_paths.add(str(destination).casefold())
        return result

    def _capture_verified(
        self, page: GoogleSearchPage, cdp: CdpConnection, query: str
    ) -> tuple[CaptureRect, PageState, str, bytes]:
        while True:
            try:
                rect = page.stable_main_rect()
                if rect.selector == "result-card-fallback":
                    self.callbacks.log(
                        "Google 기본 본문 선택자를 찾지 못해 검색결과 카드 기준으로 캡처 영역을 계산했습니다."
                    )
                self._checkpoint()
                state, search_url = page.verified_result(query)
                png = capture_png(cdp, rect)
                final_state, final_url = page.verified_result(query)
                if final_state != state or search_url_identity(final_url) != search_url_identity(search_url):
                    raise CaptureError("캡처 중 검색결과가 변경되었습니다.")
                return rect, state, search_url, png
            except UserActionRequiredError as exc:
                try:
                    state = PageState(str(exc))
                except ValueError:
                    state = page.page_state()
                state = self._resolve_user_action(page, state)
                if state == PageState.NETWORK_ERROR:
                    raise CaptureError("Google 검색 결과 페이지에 네트워크 오류가 있습니다.")
                if state not in {PageState.SEARCH_RESULTS, PageState.NO_RESULTS}:
                    raise CaptureError(f"예상하지 못한 페이지 상태: {state.value}")

    def _resolve_user_action(self, page: GoogleSearchPage, state: PageState) -> PageState:
        while state in {PageState.CONSENT_REQUIRED, PageState.CAPTCHA_REQUIRED}:
            if self.config.headless:
                raise UserActionRequiredError(f"{state.value}: --headless 없이 실행해 Chrome에서 직접 처리하세요.")
            label = "Google 동의 화면" if state == PageState.CONSENT_REQUIRED else "Google CAPTCHA 화면"
            self._checkpoint()
            self.control.prepare_user_action()
            message = f"{label}을 Chrome에서 처리한 뒤 'Chrome 확인 완료'를 누르세요."

            def pause_while_waiting() -> None:
                if self.control.checkpoint(self._announce_pause) and self.control.user_action_pending:
                    self._set_state(BatchState.USER_ACTION_REQUIRED, message)

            self._set_state(BatchState.USER_ACTION_REQUIRED, message)
            self.callbacks.log(f"사용자 조치 필요: {label}")
            self.callbacks.user_action_required(state.value, label)
            self.control.wait_for_user_action(pause_while_waiting)
            self._set_state(BatchState.RUNNING, "사용자 조치 후 상태를 다시 확인합니다.")
            self._checkpoint()
            page.wait_document_ready()
            state = page.page_state()
        return state

    def _announce_pause(self) -> None:
        self._set_state(BatchState.PAUSED, "일시정지했습니다.")

    def _checkpoint(self) -> None:
        previous = self._current_state
        if previous in (BatchState.COMPLETED, BatchState.FAILED, BatchState.STOPPED):
            return  # 종료용 Browser.close는 정지 또는 중단 요청으로 막지 않는다.
        if self.control.checkpoint(self._announce_pause):
            self._set_state(previous, "작업을 재개했습니다.")

    def _interruptible_sleep(self, seconds: float) -> None:
        deadline = self.control.active_time() + seconds
        while True:
            self._checkpoint()
            remaining = deadline - self.control.active_time()
            if remaining <= 0:
                return
            time.sleep(min(0.2, remaining))

    def _emit_progress(self, summary: BatchSummary) -> None:
        self.callbacks.progress_changed(
            summary.completed,
            summary.total,
            summary.succeeded,
            summary.failed,
        )

    def _set_state(
        self,
        state: BatchState,
        message: str,
        *,
        persist: bool = True,
    ) -> None:
        self._current_state = state
        self.callbacks.state_changed(state.value, message)

        if not persist or self.repository is None or self.run_id is None:
            return

        status_map = {
            BatchState.PREPARING: RunStatus.PREPARING,
            BatchState.RUNNING: RunStatus.RUNNING,
            BatchState.PAUSED: RunStatus.PAUSED,
            BatchState.USER_ACTION_REQUIRED: RunStatus.USER_ACTION_REQUIRED,
            BatchState.STOPPING: RunStatus.STOPPING,
            BatchState.STOPPED: RunStatus.STOPPED,
            BatchState.COMPLETED: RunStatus.COMPLETED,
            BatchState.FAILED: RunStatus.FAILED,
        }
        run_status = status_map.get(state)
        if run_status is not None:
            self.repository.set_run_status(self.run_id, run_status, message)

    def _close_browser(
        self,
        *,
        force: bool = False,
    ) -> None:
        if self._browser is None:
            return
        session, cdp, _ = self._browser
        self._browser = None
        should_close = force or not self.config.keep_chrome_open
        if should_close and cdp.connected:
            try:
                cdp.call("Browser.close", timeout=3.0)
            except Exception:
                pass
        cdp.close()
        if should_close:
            session.stop()
        else:
            self.callbacks.log("설정에 따라 Chrome을 열어 둡니다.")
