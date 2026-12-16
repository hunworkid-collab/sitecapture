"""CDP PNG 캡처, 검증, 원자적 저장."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import uuid
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

from PySide6.QtCore import QLockFile
from PySide6.QtGui import QImage

from .cdp import CdpConnection
from .errors import CdpError, CaptureError
from .models import CaptureRect, CaptureResult
from .paths import metadata_matches

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_TRANSACTION_SUFFIX = ".capture-txn"


def capture_png(cdp: CdpConnection, rect: CaptureRect) -> bytes:
    if rect.width > 32767 or rect.height > 32767:
        raise CaptureError(
            f"캡처 영역이 단일 이미지 제한을 초과합니다: {rect.width}x{rect.height}"
        )

    result = cdp.call(
        "Page.captureScreenshot",
        {
            "format": "png",
            "fromSurface": True,
            "captureBeyondViewport": True,
            "clip": rect.as_cdp_clip(),
        },
        timeout=60.0,
    )
    encoded = result.get("data")
    if not isinstance(encoded, str) or not encoded:
        raise CdpError("Page.captureScreenshot 응답에 이미지 데이터가 없습니다.")
    try:
        return base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise CaptureError(f"PNG Base64 디코딩 실패: {exc}") from exc


def validate_png(data: bytes) -> tuple[int, int]:
    if len(data) < 33 or not data.startswith(PNG_SIGNATURE):
        raise CaptureError("저장하려는 데이터가 유효한 PNG 형식이 아닙니다.")
    if data[12:16] != b"IHDR":
        raise CaptureError("PNG IHDR 청크를 찾지 못했습니다.")
    width, height = struct.unpack(">II", data[16:24])
    if width <= 0 or height <= 0:
        raise CaptureError(f"PNG 크기가 올바르지 않습니다: {width}x{height}")
    if not data.endswith(b"\0\0\0\0IEND\xaeB`\x82"):
        raise CaptureError("PNG 데이터가 끝까지 저장되지 않았습니다.")
    image = QImage.fromData(data)
    if image.isNull() or (image.width(), image.height()) != (width, height):
        raise CaptureError("PNG 이미지를 디코딩하지 못했습니다.")
    return width, height


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.part"
    )
    try:
        _write_bytes(temporary, data)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass


def _write_bytes(path: Path, data: bytes) -> None:
    with path.open("wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    atomic_write_bytes(path, encoded)


def _capture_lock(path: Path) -> QLockFile:
    lock = QLockFile(str(path.with_suffix(".lock")))
    lock.setStaleLockTime(0)
    return lock


def _transaction_directory(path: Path) -> Path:
    return path.with_name(path.name + _TRANSACTION_SUFFIX)


def _recover_capture(path: Path) -> bool:
    """대상 파일 잠금을 보유한 상태에서 복구하거나 완료된 저장을 정리한다."""
    transaction = _transaction_directory(path)
    if transaction.is_symlink():
        raise OSError(f"캡처 복구 경로가 심볼릭 링크입니다: {transaction}")
    if not transaction.exists():
        return False

    prepared = transaction / "prepared"
    new_png = transaction / "new.png"
    new_json = transaction / "new.json"
    previous = transaction / "previous.json"
    no_previous = transaction / "no-previous-json"
    restoring = transaction / "restoring.json"
    if prepared.exists() and new_png.exists() and not new_json.exists():
        # PNG 교체 전 종료됐다면 PNG는 그대로 있으므로 JSON만 복원한다.
        metadata = path.with_suffix(".json")
        if no_previous.exists():
            metadata.unlink(missing_ok=True)
        else:
            _write_bytes(restoring, previous.read_bytes())
            os.replace(restoring, metadata)

    # 복구나 커밋이 끝났음을 먼저 표시한다. 이후 정리가 중단되어도 재복구하지 않는다.
    prepared.unlink(missing_ok=True)
    for staged in (new_png, new_json, previous, no_previous, restoring):
        staged.unlink(missing_ok=True)
    for partial in transaction.glob("new.json.*.part"):
        partial.unlink()
    transaction.rmdir()
    return True


def recover_interrupted_captures(output_root: Path) -> Iterator[str]:
    try:
        transactions = sorted(output_root.glob(f"????-??-??/*/*.png{_TRANSACTION_SUFFIX}"))
    except OSError as exc:
        yield f"중단된 캡처 저장 확인 실패: {output_root}: {exc}"
        return
    for transaction in transactions:
        path = transaction.with_name(transaction.name.removesuffix(_TRANSACTION_SUFFIX))
        lock = _capture_lock(path)
        if not lock.tryLock(0):
            if lock.error() != QLockFile.LockError.LockFailedError:
                yield f"중단된 캡처 저장 복구 잠금 실패: {path}"
            continue
        try:
            recovered = _recover_capture(path)
        except OSError as exc:
            message = f"중단된 캡처 저장 복구 실패: {path}: {exc}"
        else:
            message = f"중단된 캡처 저장 정리: {path}" if recovered else ""
        finally:
            lock.unlock()
        if message:
            yield message


def save_capture(result: CaptureResult, png: bytes, *, overwrite: bool) -> None:
    path = result.path
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = path.with_suffix(".json")
    lock = _capture_lock(path)
    if not lock.tryLock(0):
        raise OSError(f"다른 작업에서 저장 중인 파일입니다: {path}")
    try:
        _recover_capture(path)
        if not overwrite and (path.exists() or metadata.exists()):
            raise FileExistsError(path)
        if result.metadata_path is None:
            if metadata.exists():
                raise FileExistsError(f"기존 작업 정보와 충돌합니다: {metadata}")
            atomic_write_bytes(path, png)
        else:
            if metadata.exists() and not metadata_matches(
                metadata, result.keyword, result.domain, result.query
            ):
                raise FileExistsError(f"다른 작업의 정보와 충돌합니다: {metadata}")
            _save_capture_pair(result, png)
    finally:
        lock.unlock()


def _save_capture_pair(result: CaptureResult, png: bytes) -> None:
    path = result.path
    metadata = path.with_suffix(".json")
    rect = result.rect
    transaction = _transaction_directory(path)
    transaction.mkdir()
    new_png = transaction / "new.png"
    new_json = transaction / "new.json"
    try:
        _write_bytes(new_png, png)
        atomic_write_json(new_json, {
            "keyword": result.keyword,
            "domain": result.domain,
            "query": result.query,
            "page_state": result.state.value,
            "captured_at": result.captured_at,
            "search_url": result.search_url,
            "screenshot_path": str(path),
            "capture_selector": rect.selector,
            "capture_rect": {"x": rect.x, "y": rect.y, "width": rect.width, "height": rect.height},
            "png_width": result.png_width,
            "png_height": result.png_height,
            "sha256": result.sha256,
        })
        if metadata.exists():
            _write_bytes(transaction / "previous.json", metadata.read_bytes())
        else:
            (transaction / "no-previous-json").touch()
        (transaction / "prepared").touch()
        os.replace(new_json, metadata)
        # 같은 파일시스템에서 PNG 교체가 끝나고 나면 두 최종 파일이 새 버전이다.
        os.replace(new_png, path)
    except BaseException as exc:
        try:
            _recover_capture(path)
        except OSError as rollback_error:
            exc.add_note(f"캡처 복구를 다음 실행까지 보류합니다: {rollback_error}")
        raise
    with suppress(OSError):
        _recover_capture(path)
