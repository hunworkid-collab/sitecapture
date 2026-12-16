from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from ..models import CaptureResult, PageState, RunConfig
from .models import (
    RunStatus,
    StoredJob,
    StoredJobStatus,
    new_id,
    run_config_from_json,
    run_config_to_json,
    utc_now_text,
)
from .schema import JOBS_TABLE_SQL, SCHEMA_STATEMENTS, SCHEMA_VERSION
from .resume import cancel_unfinished_jobs, find_resumable_run_id
from ..query import build_search_jobs


class JobRepository:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
        except sqlite3.Error:
            connection.rollback()
            raise
        else:
            connection.commit()
        finally:
            connection.close()

    def initialize(self) -> None:
        with self._db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            tables = {row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )}
            if "app_meta" in tables:
                version = connection.execute(
                    "SELECT value FROM app_meta WHERE key = 'schema_version'"
                ).fetchone()
                if version and (not version[0].isdecimal() or int(version[0]) > SCHEMA_VERSION):
                    raise sqlite3.DatabaseError("지원하지 않는 작업 이력 버전입니다.")
            # 이전 버전이 테이블 이름을 변경한 직후 중단된 경우를 복구한다.
            interrupted = "jobs_v1" in tables
            if interrupted and "jobs" in tables:
                if connection.execute("SELECT 1 FROM jobs LIMIT 1").fetchone():
                    raise sqlite3.DatabaseError("jobs와 jobs_v1에 모두 기록이 있어 자동 병합할 수 없습니다.")
                connection.execute("DROP TABLE jobs")
            if interrupted:
                connection.execute("ALTER TABLE jobs_v1 RENAME TO jobs")
            migrate = interrupted or self._needs_v2_migration(connection)
            if migrate:
                self._migrate_to_v2(connection)
            for statement in SCHEMA_STATEMENTS:
                connection.execute(statement)
            if migrate:
                for row in connection.execute("SELECT id FROM runs").fetchall():
                    self._refresh_counts(connection, row[0])
            connection.execute(
                "INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)",
                ("schema_version", str(SCHEMA_VERSION)),
            )

    @staticmethod
    def _needs_v2_migration(connection: sqlite3.Connection) -> bool:
        jobs_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'jobs'"
        ).fetchone()
        if jobs_table is None:
            return False
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(jobs)")
        }
        return bool(columns & {"retryable", "next_attempt_at", "attempts"})

    @staticmethod
    def _migrate_to_v2(connection: sqlite3.Connection) -> None:
        connection.execute("DROP TABLE IF EXISTS events")
        connection.execute("DROP INDEX IF EXISTS idx_jobs_retry_due")
        connection.execute("ALTER TABLE jobs RENAME TO jobs_v1")
        connection.execute(JOBS_TABLE_SQL)
        columns = (
            "id, run_id, sequence, keyword_index, keyword_original, keyword_normalized, domain, query, "
            "status, max_attempts, created_at, updated_at, screenshot_path, last_error_message"
        )
        connection.execute(
            f"INSERT INTO jobs ({columns}) "
            "SELECT id, run_id, sequence, keyword_index, keyword_original, keyword_normalized, domain, query, "
            "CASE status WHEN 'retry_wait' THEN 'pending' WHEN 'skipped_existing' THEN 'cancelled' ELSE status END, max_attempts, "
            "created_at, updated_at, screenshot_path, last_error_message FROM jobs_v1"
        )
        old, new = connection.execute(
            "SELECT (SELECT COUNT(*) FROM jobs_v1), (SELECT COUNT(*) FROM jobs)"
        ).fetchone()
        if old != new:
            raise sqlite3.IntegrityError("작업 이력 이전 건수가 일치하지 않습니다.")
        connection.execute("DROP TABLE jobs_v1")

    def create_run(self, config: RunConfig) -> str:
        run_id = new_id()
        now = utc_now_text()
        jobs = build_search_jobs(config)
        title = datetime.now().strftime("%Y-%m-%d %H:%M")
        with self._db() as connection:
            connection.execute(
                "INSERT INTO runs (id, title, status, config_json, output_root, profile_dir, total_jobs, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, title, RunStatus.CREATED.value, run_config_to_json(config), str(config.output_root), str(config.profile_dir), len(jobs), now, now),
            )
            connection.executemany(
                "INSERT INTO jobs (id, run_id, sequence, keyword_index, keyword_original, keyword_normalized, domain, query, status, max_attempts, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (new_id(), run_id, job.sequence, job.keyword_index, job.keyword_original, job.keyword_normalized, job.domain, job.query, StoredJobStatus.PENDING.value, config.max_attempts, now, now)
                    for job in jobs
                ],
            )
        return run_id

    def recover_interrupted_runs(self) -> int:
        now = utc_now_text()
        active_statuses = (RunStatus.PREPARING.value, RunStatus.RUNNING.value, RunStatus.PAUSED.value, RunStatus.USER_ACTION_REQUIRED.value, RunStatus.STOPPING.value)
        placeholders = ",".join("?" for _ in active_statuses)
        with self._db() as connection:
            connection.execute(
                f"UPDATE jobs SET status = ?, updated_at = ? "
                f"WHERE run_id IN (SELECT id FROM runs WHERE status IN ({placeholders})) "
                "AND status = ?",
                (
                    StoredJobStatus.PENDING.value,
                    now,
                    *active_statuses,
                    StoredJobStatus.RUNNING.value,
                ),
            )
            cursor = connection.execute(
                f"UPDATE runs SET status = ?, updated_at = ?, last_message = ? WHERE status IN ({placeholders})",
                (RunStatus.INTERRUPTED.value, now, "프로그램이 정상적으로 종료되지 않았습니다.", *active_statuses),
            )
            recovered_count = cursor.rowcount
        return recovered_count

    def latest_resumable_run_id(self) -> str | None:
        with self._db() as connection:
            return find_resumable_run_id(connection)

    def decline_resume(self, run_id: str) -> None:
        with self._db() as connection:
            cancel_unfinished_jobs(connection, run_id, now := utc_now_text())
            self._refresh_counts(connection, run_id)
            connection.execute(
                "UPDATE runs SET status = ?, updated_at = ?, finished_at = ?, last_message = ? WHERE id = ?",
                (RunStatus.STOPPED.value, now, now, "사용자가 이전 작업 재개를 선택하지 않았습니다.", run_id),
            )

    def load_config(self, run_id: str) -> RunConfig:
        with self._db() as connection:
            row = connection.execute("SELECT config_json FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"실행을 찾을 수 없습니다: {run_id}")
        return run_config_from_json(str(row["config_json"]))

    def pending_jobs(self, run_id: str, *, include_failed: bool = False) -> list[StoredJob]:
        with self._db() as connection:
            rows = connection.execute(
                "SELECT id, sequence, keyword_original, keyword_normalized, domain, query, status, max_attempts "
                "FROM jobs WHERE run_id = ? AND (status IN ('pending', 'running') "
                "OR (? AND status = 'failed')) ORDER BY sequence",
                (run_id, include_failed),
            ).fetchall()
        return [
            StoredJob(
                id=str(row["id"]), sequence=int(row["sequence"]),
                keyword_original=str(row["keyword_original"]), keyword_normalized=str(row["keyword_normalized"]), domain=str(row["domain"]), query=str(row["query"]),
                status=StoredJobStatus(str(row["status"])), max_attempts=int(row["max_attempts"]),
            )
            for row in rows
        ]

    def pending_job_count(self, run_id: str) -> int:
        with self._db() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS remaining FROM jobs WHERE run_id = ? AND status IN ('pending', 'running')",
                (run_id,),
            ).fetchone()
        return int(row["remaining"] if row is not None else 0)

    def set_run_status(self, run_id: str, status: RunStatus, message: str = "") -> None:
        now = utc_now_text()
        with self._db() as connection:
            if status == RunStatus.RUNNING:
                connection.execute(
                    "UPDATE runs SET status = ?, started_at = COALESCE(started_at, ?), finished_at = NULL, updated_at = ?, last_message = ? WHERE id = ?",
                    (status.value, now, now, message, run_id),
                )
            else:
                connection.execute(
                    "UPDATE runs SET status = ?, updated_at = ?, last_message = ? WHERE id = ?",
                    (status.value, now, message, run_id),
                )

    def _set_job_status(
        self, job_id: str, status: StoredJobStatus, *, path: str = "", error: str = "",
        csv_row: dict[str, str | int] | None = None,
    ) -> str | None:
        now = utc_now_text()
        with self._db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT jobs.run_id, jobs.status, runs.output_root FROM jobs "
                "JOIN runs ON runs.id = jobs.run_id WHERE jobs.id = ?", (job_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"작업을 찾을 수 없습니다: {job_id}")
            connection.execute(
                "UPDATE jobs SET status=?, updated_at=?, screenshot_path=?, last_error_message=? WHERE id=?",
                (status.value, now, path, error, job_id),
            )
            before = self._counts_for_status(StoredJobStatus(row["status"]))
            after = self._counts_for_status(status)
            if before != after:
                delta = tuple(new - old for old, new in zip(before, after))
                connection.execute(
                    "UPDATE runs SET completed_jobs=completed_jobs+?, succeeded_jobs=succeeded_jobs+?, "
                    "failed_jobs=failed_jobs+?, cancelled_jobs=cancelled_jobs+?, updated_at=? WHERE id=?",
                    (*delta, now, row["run_id"]),
                )
            if csv_row is not None:
                record_id = new_id()
                connection.execute(
                    "INSERT INTO csv_outbox (id, output_root, row_json) VALUES (?, ?, ?)",
                    (record_id, str(Path(row["output_root"]).absolute()), json.dumps(csv_row, ensure_ascii=False)),
                )
                return record_id
        return None

    def pending_csv_roots(self) -> list[Path]:
        with self._db() as connection:
            return [Path(row[0]) for row in connection.execute("SELECT DISTINCT output_root FROM csv_outbox")]

    def pending_csv(self, output_root: Path) -> list[tuple[str, str]]:
        with self._db() as connection:
            rows = connection.execute(
                "SELECT id, row_json FROM csv_outbox WHERE output_root = ? ORDER BY rowid",
                (str(output_root.absolute()),),
            )
            return [(row["id"], row["row_json"]) for row in rows]

    def confirm_csv(self, record_id: str) -> None:
        with self._db() as connection:
            connection.execute("DELETE FROM csv_outbox WHERE id = ?", (record_id,))

    @staticmethod
    def _counts_for_status(status: StoredJobStatus) -> tuple[int, int, int, int]:
        success = int(status in (StoredJobStatus.SUCCESS, StoredJobStatus.NO_RESULTS_CAPTURED))
        failed = int(status == StoredJobStatus.FAILED)
        cancelled = int(status == StoredJobStatus.CANCELLED)
        return success + failed + cancelled, success, failed, cancelled

    def mark_job_running(self, job_id: str) -> None:
        self._set_job_status(job_id, StoredJobStatus.RUNNING)

    def mark_job_success(
        self, job_id: str, result: CaptureResult, *, csv_row: dict[str, str | int] | None = None
    ) -> str | None:
        status = StoredJobStatus.NO_RESULTS_CAPTURED if result.state == PageState.NO_RESULTS else StoredJobStatus.SUCCESS
        return self._set_job_status(job_id, status, path=str(result.path), csv_row=csv_row)

    def mark_job_failed(
        self, job_id: str, error: Exception, *, csv_row: dict[str, str | int] | None = None
    ) -> str | None:
        return self._set_job_status(job_id, StoredJobStatus.FAILED, error=str(error), csv_row=csv_row)

    def finish_run(self, run_id: str, *, stopped: bool = False) -> None:
        now = utc_now_text()
        status = RunStatus.STOPPED if stopped else RunStatus.COMPLETED
        message = "사용자가 작업을 중단했습니다." if stopped else "모든 작업을 처리했습니다."
        with self._db() as connection:
            self._refresh_counts(connection, run_id)
            connection.execute(
                "UPDATE runs SET status = ?, updated_at = ?, finished_at = ?, last_message = ? WHERE id = ?",
                (status.value, now, now, message, run_id),
            )

    def finalize_run(self, run_id: str, message: str) -> int:
        now = utc_now_text()
        with self._db() as connection:
            self._refresh_counts(connection, run_id)
            row = connection.execute(
                "SELECT COUNT(*) AS remaining FROM jobs WHERE run_id = ? AND status IN ('pending', 'running')",
                (run_id,),
            ).fetchone()
            remaining = int(row["remaining"] if row is not None else 0)
            if remaining:
                final_status = RunStatus.INTERRUPTED
                final_message = f"{message}, 미실행 {remaining}건 보존"
                connection.execute(
                    "UPDATE runs SET status = ?, finished_at = NULL, updated_at = ?, last_message = ? WHERE id = ?",
                    (final_status.value, now, final_message, run_id),
                )
            else:
                final_status = RunStatus.COMPLETED
                connection.execute(
                    "UPDATE runs SET status = ?, finished_at = ?, updated_at = ?, last_message = ? WHERE id = ?",
                    (final_status.value, now, now, message, run_id),
                )
        return remaining

    @staticmethod
    def _refresh_counts(connection: sqlite3.Connection, run_id: str) -> None:
        row = connection.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN status IN ('success', 'no_results_captured', 'failed', 'cancelled') THEN 1 ELSE 0 END) AS completed, "
            "SUM(CASE WHEN status IN ('success', 'no_results_captured') THEN 1 ELSE 0 END) AS succeeded, "
            "SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed, "
            "SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled "
            "FROM jobs WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        if row is None:
            return
        connection.execute(
            "UPDATE runs SET total_jobs = ?, completed_jobs = ?, succeeded_jobs = ?, failed_jobs = ?, cancelled_jobs = ?, updated_at = ? WHERE id = ?",
            (int(row["total"] or 0), int(row["completed"] or 0), int(row["succeeded"] or 0), int(row["failed"] or 0), int(row["cancelled"] or 0), utc_now_text(), run_id),
        )

    def run_counts(self, run_id: str) -> tuple[int, int, int, int]:
        with self._db() as connection:
            row = connection.execute(
                """
                SELECT
                    total_jobs,
                    completed_jobs,
                    succeeded_jobs,
                    failed_jobs
                FROM runs
                WHERE id = ?
                """,
                (run_id,),
            ).fetchone()

        if row is None:
            raise KeyError(f"실행을 찾을 수 없습니다: {run_id}")

        return (
            int(row["total_jobs"]),
            int(row["completed_jobs"]),
            int(row["succeeded_jobs"]),
            int(row["failed_jobs"]),
        )

    def reset_job_pending(self, job_id: str) -> None:
        self._set_job_status(job_id, StoredJobStatus.PENDING)

    def retry_failed_jobs(self, run_id: str) -> int:
        now = utc_now_text()
        with self._db() as connection:
            cursor = connection.execute(
                """
                UPDATE jobs
                SET status = ?, updated_at = ?, last_error_message = ''
                WHERE run_id = ? AND status = ?
                """,
                (
                    StoredJobStatus.PENDING.value,
                    now,
                    run_id,
                    StoredJobStatus.FAILED.value,
                ),
            )
            retried = cursor.rowcount
            self._refresh_counts(connection, run_id)
            connection.execute(
                "UPDATE runs SET status = ?, finished_at = NULL, updated_at = ?, last_message = ? WHERE id = ?",
                (
                    RunStatus.CREATED.value,
                    now,
                    "실패한 작업을 다시 실행합니다.",
                    run_id,
                ),
            )
        return retried

    def failed_job_ids(self, run_id: str) -> frozenset[str]:
        with self._db() as connection:
            rows = connection.execute(
                "SELECT id FROM jobs WHERE run_id = ? AND status = ? ORDER BY sequence",
                (run_id, StoredJobStatus.FAILED.value),
            ).fetchall()
        return frozenset(str(row["id"]) for row in rows)

    def job_display_rows(self, run_id: str) -> list[tuple[int, str, str, str]]:
        with self._db() as connection:
            rows = connection.execute(
                "SELECT sequence, status, screenshot_path, last_error_message "
                "FROM jobs WHERE run_id = ? ORDER BY sequence",
                (run_id,),
            ).fetchall()

        return [
            (
                int(row["sequence"]),
                str(row["status"]),
                str(row["screenshot_path"] or ""),
                str(row["last_error_message"] or ""),
            )
            for row in rows
        ]
