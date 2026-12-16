"""인터넷 없이 Chrome 실행→CDP→검색창 입력→본문 캡처를 점검하는 통합 테스트.

실행:
    python tests/integration_local_cdp.py
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from site_capture.capture import capture_png, sha256_hex, validate_png  # noqa: E402
from site_capture.cdp import CdpConnection  # noqa: E402
from site_capture.chrome import ChromeSession, locate_chrome  # noqa: E402
from site_capture.google import GoogleSearchPage, _STATE_SCRIPT  # noqa: E402
from site_capture.execution import BatchControl  # noqa: E402
from site_capture.models import PageState, RunConfig  # noqa: E402
from site_capture.runner import BatchRunner  # noqa: E402


def main() -> int:
    temporary = Path(tempfile.mkdtemp(prefix="site-capture-integration-"))
    output = temporary / "local_cdp_capture.png"
    session = ChromeSession(
        executable=locate_chrome(),
        profile_dir=temporary / "profile",
        width=1440,
        height=1000,
        headless=True,
    )
    cdp: CdpConnection | None = None

    try:
        session.start()
        target = session.get_page_target()
        cdp = CdpConnection(target["webSocketDebuggerUrl"], default_timeout=20)
        cdp.connect()
        page = GoogleSearchPage(
            cdp,
            viewport_width=1440,
            viewport_height=1000,
            timeout_seconds=20,
            stabilization_interval_seconds=0.2,
            stabilization_required_count=2,
        )
        page.initialize()

        html = r'''<!doctype html>
<html lang="ko">
<head><meta charset="utf-8"><title>로컬 검색 테스트</title></head>
<body>
  <form><textarea name="q" aria-label="검색"></textarea></form>
  <script>
    document.querySelector("textarea").addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      document.body.innerHTML = `
        <form><textarea name="q" aria-label="search">site:example.com 테스트키워드</textarea></form>
        <header style="height:120px">캡처에서 제외할 상단</header>
        <div id="search" style="margin-left:180px;width:760px;padding:20px;border:1px solid #ddd">
          <a href="#"><h3>테스트 검색결과 1 no internet 검색결과가 없습니다</h3></a><p>본문 내용입니다.</p>
          <a href="#"><h3>테스트 검색결과 2</h3></a><p>추가 본문 내용입니다.</p>
          <div style="height:900px">긴 본문 영역</div>
        </div>
        <footer style="height:200px">캡처에서 제외할 푸터</footer>`;
    });
  </script>
</body>
</html>'''
        frame_tree = cdp.call("Page.getFrameTree")
        frame_id = frame_tree["frameTree"]["frame"]["id"]
        cdp.call("Page.setDocumentContent", {"frameId": frame_id, "html": html})
        page.wait_document_ready()

        page.submit_search_box("site:example.com 테스트키워드")
        state = page.wait_for_terminal_state()
        if state != PageState.SEARCH_RESULTS:
            raise AssertionError(f"검색결과 상태가 아닙니다: {state}")

        if page.inspect_state()["query"] != "site:example.com 테스트키워드":
            raise AssertionError("화면에 표시된 검색식을 읽지 못했습니다.")
        rect = page.stable_main_rect()
        if rect.y != 0:
            raise AssertionError(f"capture does not start at page top: {rect}")
        if rect.selector != "search-results-with-search-box":
            raise AssertionError(f"unexpected capture selector: {rect.selector}")
        png = capture_png(cdp, rect)
        width, height = validate_png(png)
        output.write_bytes(png)

        # 로컬 문서에서 Google URL과 탐색만 대체하고 나머지는 실제 Chrome으로 검증한다.
        query = "site:example.com 테스트키워드"
        url = "https://www.google.com/search?" + urlencode({"q": query})
        inspect = page.inspect_state
        config = RunConfig(
            ("테스트키워드",), ("example.com",), temporary, temporary / "profile",
            search_mode="direct-url", max_attempts=1,
        )
        runner = BatchRunner(config, BatchControl())
        with patch.object(page, "search_direct_url"), patch.object(
            page, "inspect_state", side_effect=lambda: inspect() | {"href": url}
        ):
            result = runner._execute_one(page, cdp, "테스트키워드", "example.com", query)
        metadata = json.loads(result.path.with_suffix(".json").read_text(encoding="utf-8"))
        if metadata["query"] != query or metadata["sha256"] != sha256_hex(result.path.read_bytes()):
            raise AssertionError("저장된 이미지와 작업 정보가 일치하지 않습니다.")

        # 로컬 문서에서 location만 검색 URL로 대체하고 실제 DOM 판정과 PNG 저장을 검사한다.
        local_state = f"((location) => {_STATE_SCRIPT})(new URL({json.dumps(url)}))"
        with patch.object(page, "search_direct_url"), patch("site_capture.google._STATE_SCRIPT", local_state):
            for body, expected in (
                ("", PageState.SEARCH_RESULTS),
                ("검색결과가 없습니다", PageState.NO_RESULTS),
            ):
                html = (
                    f'<!doctype html><input name="q" value="{query}">'
                    f'<main style="height:550px">{body}</main>'
                )
                cdp.call("Page.setDocumentContent", {"frameId": frame_id, "html": html})
                result = runner._execute_one(page, cdp, "테스트키워드", "example.com", query)
                if result.state != expected or not result.path.is_file():
                    raise AssertionError(f"빈 본문 또는 결과 없음 캡처 실패: {result}")
                validate_png(result.path.read_bytes())
                print(f"{body or '빈 본문'} 캡처 성공 ({result.state.value})")

        fallback_html = r'''<!doctype html>
<html lang="ko">
<head><meta charset="utf-8"><title>로컬 fallback 테스트</title></head>
<body>
  <header style="height:120px">캡처에서 제외할 상단</header>
  <section style="margin-left:180px;width:760px">
    <div style="width:760px;padding:20px;border:1px solid #ddd">
      <a href="#"><h3>fallback 검색결과 1</h3></a><p>fallback 본문 내용입니다.</p>
    </div>
    <div style="width:760px;padding:20px;border:1px solid #ddd">
      <a href="#"><h3>fallback 검색결과 2</h3></a><p>추가 fallback 본문 내용입니다.</p>
    </div>
  </section>
  <footer style="height:200px">캡처에서 제외할 푸터</footer>
</body>
</html>'''
        frame_tree = cdp.call("Page.getFrameTree")
        frame_id = frame_tree["frameTree"]["frame"]["id"]
        cdp.call("Page.setDocumentContent", {"frameId": frame_id, "html": fallback_html})
        page.wait_document_ready()
        fallback_state = page.wait_for_terminal_state()
        if fallback_state != PageState.SEARCH_RESULTS:
            raise AssertionError(f"fallback 검색결과 상태가 아닙니다: {fallback_state}")
        fallback_rect = page.stable_main_rect()
        if fallback_rect.y != 0:
            raise AssertionError(f"fallback capture does not start at page top: {fallback_rect}")
        if fallback_rect.selector != "result-card-fallback":
            raise AssertionError(f"fallback 선택자가 아닙니다: {fallback_rect.selector}")
        fallback_png = capture_png(cdp, fallback_rect)
        fallback_width, fallback_height = validate_png(fallback_png)

        print(f"통합 테스트 성공: state={state.value}")
        print(f"캡처 영역: {rect}")
        print(f"PNG: {width}x{height}, {output}")
        print(f"fallback 캡처 영역: {fallback_rect}")
        print(f"fallback PNG: {fallback_width}x{fallback_height}")
        return 0
    finally:
        if cdp is not None:
            try:
                cdp.call("Browser.close", timeout=5)
            except Exception:
                pass
            cdp.close()
        session.stop()
        # 성공 이미지 경로를 출력한 뒤 테스트 임시 폴더는 지우지 않는다.
        # 실패하여 이미지가 없을 때만 정리한다.
        if not output.exists():
            shutil.rmtree(temporary, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
