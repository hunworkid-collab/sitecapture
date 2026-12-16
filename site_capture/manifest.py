from __future__ import annotations

import csv
import json
import os
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QLockFile

from .capture import atomic_write_json
from .models import CaptureResult, PageState
from .persistence import JobRepository


@dataclass(slots=True)
class CsvRecovery:
    recovered: int = 0
    duplicates: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def failed(self) -> int:
        return len(self.errors)

    @property
    def summary(self) -> str:
        return f"CSV 복구: 복구 {self.recovered}건, 중복 {self.duplicates}건, 실패 {self.failed}건"


class ResultManifest:
    FIELDNAMES = (
        "recorded_at",
        "sequence",
        "keyword",
        "domain",
        "query",
        "status",
        "page_state",
        "search_url",
        "screenshot_path",
        "png_width",
        "png_height",
        "capture_selector",
        "sha256",
        "error_type",
        "error_message",
    )

    def __init__(self, output_root: Path) -> None:
        self.output_root = Path(output_root)

    def append_success(
        self,
        *,
        sequence: int,
        keyword: str,
        domain: str,
        query: str,
        result: CaptureResult,
    ) -> Path:
        row = self.success_row(sequence=sequence, keyword=keyword, domain=domain, query=query, result=result)
        return self.append_row(row)

    def success_row(
        self,
        *,
        sequence: int,
        keyword: str,
        domain: str,
        query: str,
        result: CaptureResult,
    ) -> dict[str, str | int]:
        recorded_at = self._parse_datetime(result.captured_at)
        status = "no_results_captured" if result.state == PageState.NO_RESULTS else "success"
        return {
            "recorded_at": recorded_at.isoformat(timespec="seconds"),
            "sequence": sequence,
            "keyword": keyword,
            "domain": domain,
            "query": query,
            "status": status,
            "page_state": result.state.value,
            "search_url": result.search_url,
            "screenshot_path": str(result.path),
            "png_width": result.png_width,
            "png_height": result.png_height,
            "capture_selector": result.rect.selector,
            "sha256": result.sha256,
            "error_type": "",
            "error_message": "",
        }

    def append_failure(
        self,
        *,
        sequence: int,
        keyword: str,
        domain: str,
        query: str,
        error: Exception,
    ) -> Path:
        row = self.failure_row(sequence=sequence, keyword=keyword, domain=domain, query=query, error=error)
        return self.append_row(row)

    def failure_row(
        self,
        *,
        sequence: int,
        keyword: str,
        domain: str,
        query: str,
        error: Exception,
    ) -> dict[str, str | int]:
        recorded_at = datetime.now().astimezone()
        return {
            "recorded_at": recorded_at.isoformat(timespec="seconds"),
            "sequence": sequence,
            "keyword": keyword,
            "domain": domain,
            "query": query,
            "status": "failed",
            "page_state": "",
            "search_url": "",
            "screenshot_path": "",
            "png_width": "",
            "png_height": "",
            "capture_selector": "",
            "sha256": "",
            "error_type": type(error).__name__,
            "error_message": str(error),
        }

    def append_row(self, row: dict[str, str | int], record_id: str | None = None) -> Path:
        day = str(row["recorded_at"])[:10]
        csv_path = self.output_root / day / "results.csv"
        try:
            self._write_row(csv_path, row)
        except OSError as exc:
            pending = csv_path.parent / ".csv-pending" / f"{record_id or uuid.uuid4().hex}.json"
            try:
                atomic_write_json(pending, row)
            except OSError as backup_error:
                raise OSError(f"{exc} · 복구 파일 저장도 실패했습니다: {backup_error}") from exc
            raise OSError(f"{exc} · 복구 파일: {pending}") from exc
        return csv_path

    def _write_row(self, path: Path, row: dict[str, str | int]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(path) + ".lock")
        if not lock.tryLock(100):
            raise OSError(f"CSV 기록 잠금 실패: {path}")
        try:
            self._append_row(path, row)
        finally:
            lock.unlock()

    def _append_row(self, path: Path, row: dict[str, str | int]) -> None:
        new = not path.exists() or path.stat().st_size == 0
        needs_newline = False
        if not new:
            with path.open("rb") as existing:
                existing.seek(-1, os.SEEK_END)
                needs_newline = existing.read(1) not in (b"\n", b"\r")
        with path.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=self.FIELDNAMES)
            if new:
                writer.writeheader()
            elif needs_newline:
                file.write("\r\n")
            writer.writerow(row)
            file.flush()
            os.fsync(file.fileno())

    def retry_pending(self, repository: JobRepository | None = None) -> CsvRecovery:
        report = CsvRecovery()
        queued: dict[Path, str] = {}
        if repository is not None:
            for record_id, payload in repository.pending_csv(self.output_root):
                try:
                    row = json.loads(payload)
                    day = datetime.fromisoformat(row["recorded_at"]).date().isoformat()
                    source = self.output_root / day / ".csv-pending" / f"{record_id}.json"
                    if not source.exists():
                        atomic_write_json(source, row)
                    queued[source] = record_id
                except (OSError, KeyError, TypeError, ValueError) as exc:
                    report.errors.append(f"CSV 대기 기록 {record_id}: {exc}")
        for directory in sorted(self.output_root.glob("????-??-??/.csv-pending")):
            try:
                pending = sorted(source for source in directory.iterdir() if source.suffix == ".json")
            except OSError as exc:
                report.errors.append(f"{directory}: {exc}")
                continue
            if not pending:
                continue

            path = directory.parent / "results.csv"
            lock = QLockFile(str(path) + ".lock")
            if not lock.tryLock(100):
                report.errors.extend(f"{source}: CSV 기록 잠금 실패 ({path})" for source in pending)
                continue
            try:
                try:
                    existing = self._read_existing_rows(path)
                except (OSError, ValueError, csv.Error) as exc:
                    report.errors.extend(f"{source}: 기존 CSV 읽기 실패 ({path}): {exc}" for source in pending)
                    continue

                for source in pending:
                    try:
                        if not source.exists():
                            continue
                        row = json.loads(source.read_text(encoding="utf-8"))
                        if (
                            not isinstance(row, dict) or set(row) != set(self.FIELDNAMES)
                            or any(type(value) not in (str, int) for value in row.values())
                        ):
                            raise ValueError("잘못된 CSV 복구 파일 형식")
                        key = tuple(str(row[field]) for field in self.FIELDNAMES)
                        duplicate = key in existing
                        if not duplicate:
                            self._append_row(path, row)
                            existing.add(key)
                        if repository is not None and source in queued:
                            repository.confirm_csv(queued[source])
                        source.unlink()
                    except (OSError, ValueError, csv.Error, RecursionError, sqlite3.Error) as exc:
                        report.errors.append(f"{source}: {exc}")
                    else:
                        if duplicate:
                            report.duplicates += 1
                        else:
                            report.recovered += 1
            finally:
                lock.unlock()
        return report

    def _read_existing_rows(self, path: Path) -> set[tuple[str, ...]]:
        # 기록 직후 종료되어 복구 파일만 남은 경우 중복을 방지한다.
        try:
            file = path.open(encoding="utf-8-sig", newline="")
        except FileNotFoundError:
            return set()
        with file:
            reader = csv.reader(file, strict=True)
            if tuple(next(reader, self.FIELDNAMES)) != self.FIELDNAMES:
                raise ValueError("CSV 열 구성이 다릅니다.")
            rows = {tuple(row) for row in reader}
            if any(len(row) != len(self.FIELDNAMES) for row in rows):
                raise ValueError("CSV 행의 열 개수가 맞지 않습니다.")
            return rows

    @staticmethod
    def _parse_datetime(value: str) -> datetime:
        try:
            result = datetime.fromisoformat(value)
        except ValueError:
            return datetime.now().astimezone()
        return result if result.tzinfo is not None else result.astimezone()
