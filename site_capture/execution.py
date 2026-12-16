from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

from .errors import RunCancelled
from .models import CaptureResult, PageState


class BatchState(str, Enum):
    IDLE = "idle"
    PREPARING = "preparing"
    RUNNING = "running"
    PAUSED = "paused"
    USER_ACTION_REQUIRED = "user_action_required"
    STOPPING = "stopping"
    STOPPED = "stopped"
    COMPLETED = "completed"
    FAILED = "failed"


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class JobUpdate:
    index: int
    total: int
    keyword: str
    domain: str
    query: str
    status: JobStatus
    message: str = ""
    path: Path | None = None
    page_state: str = ""

    @property
    def no_results_captured(self) -> bool:
        return self.status == JobStatus.SUCCESS and self.page_state == PageState.NO_RESULTS.value


@dataclass(slots=True)
class BatchSummary:
    total: int
    completed: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0
    remaining: int = 0
    stopped: bool = False
    csv_failures: int = 0
    results: list[CaptureResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _noop(*_args: object, **_kwargs: object) -> None:
    return None


@dataclass(slots=True)
class RunnerCallbacks:
    log: Callable[[str], None] = _noop
    state_changed: Callable[[str, str], None] = _noop
    job_changed: Callable[[JobUpdate], None] = _noop
    progress_changed: Callable[[int, int, int, int], None] = _noop
    user_action_required: Callable[[str, str], None] = _noop


class BatchControl:
    def __init__(self) -> None:
        self._condition = threading.Condition(threading.RLock())
        self._paused = False
        self._paused_seconds = 0.0
        self._stop_requested = False
        self._awaiting_user_action = False
        self._user_action_confirmed = False

    @property
    def pause_requested(self) -> bool:
        with self._condition:
            return self._paused

    @property
    def stop_requested(self) -> bool:
        with self._condition:
            return self._stop_requested

    @property
    def user_action_pending(self) -> bool:
        with self._condition:
            return self._awaiting_user_action and not self._user_action_confirmed

    def request_pause(self) -> None:
        with self._condition:
            if self._stop_requested:
                return
            self._paused = True
            self._condition.notify_all()

    def request_resume(self) -> None:
        with self._condition:
            self._paused = False
            self._condition.notify_all()

    def request_stop(self) -> None:
        with self._condition:
            self._stop_requested = True
            self._paused = False
            self._awaiting_user_action = False
            self._condition.notify_all()

    def active_time(self) -> float:
        with self._condition:
            return time.monotonic() - self._paused_seconds

    def checkpoint(self, on_pause: Callable[[], None] | None = None) -> bool:
        with self._condition:
            self._check_stop()
            if not self._paused:
                return False
            started = time.monotonic()

        # 상태 통지와 SQLite 기록 동안에도 UI의 재개·중단 요청을 받는다.
        try:
            if on_pause is not None:
                on_pause()
            with self._condition:
                self._condition.wait_for(lambda: not self._paused or self._stop_requested)
                self._check_stop()
        finally:
            with self._condition:
                self._paused_seconds += time.monotonic() - started
        return True

    def prepare_user_action(self) -> None:
        with self._condition:
            self._check_stop()
            self._awaiting_user_action = True
            self._user_action_confirmed = False

    def confirm_user_action(self) -> bool:
        with self._condition:
            if not self._awaiting_user_action or self._user_action_confirmed:
                return False
            self._user_action_confirmed = True
            self._condition.notify_all()
            return True

    def wait_for_user_action(self, checkpoint: Callable[[], None]) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(
                    lambda: self._paused or self._stop_requested or self._user_action_confirmed
                )
                self._check_stop()
                if not self._paused:
                    self._awaiting_user_action = False
                    return
            checkpoint()

    def _check_stop(self) -> None:
        if self._stop_requested:
            raise RunCancelled("사용자가 작업 중단을 요청했습니다.")
