# 명령줄에서 캡처하기

[시작 안내](../README.md)에 따라 소스 코드와 가상환경을 준비하세요. 아래 명령은 프로젝트 폴더에서 PowerShell로 실행합니다.

## 키워드 한 건 테스트

```powershell
.\.venv\Scripts\python.exe -m site_capture.cli --keyword "점검 단어" --domain example.com
```

기본 설정은 Chrome 검색창에 `site:example.com 점검 단어`를 입력하고 Windows 다운로드 폴더에 결과를 저장합니다.

## TXT 파일로 여러 도메인 검색

`keywords.txt`에 키워드를 한 줄에 하나씩 적으세요. UTF-8 BOM, UTF-8, CP949를 지원합니다. 도메인마다 `--domain`을 반복합니다.

```powershell
.\.venv\Scripts\python.exe -m site_capture.cli `
  --keyword-file .\keywords.txt `
  --domain example.com `
  --domain sub.example.com `
  --output-dir "C:\Captures" `
  --delay 5
```

| 옵션 | 동작 |
|---|---|
| `--keyword` | 키워드를 직접 지정합니다. 여러 번 지정하거나 파일과 함께 사용할 수 있습니다. |
| `--exact` | 키워드를 큰따옴표로 감싸 정확한 문구로 검색합니다. |
| `--search-mode direct-url` | 검색 결과 URL로 바로 이동합니다. 기본값은 `search-box`입니다. |
| `--delay`, `--timeout` | 작업 간 대기 시간과 페이지·CDP 제한시간을 초 단위로 지정합니다. |
| `--chrome-path` | Chrome을 자동으로 찾지 못하면 실행 파일의 경로를 지정합니다. |
| `--overwrite`, `--no-metadata` | 각각 덮어쓰기를 허용하거나 PNG 옆의 JSON 저장을 끕니다. |
| `--headless` | Chrome 창을 표시하지 않습니다. CAPTCHA나 동의가 필요하면 해당 항목이 실패합니다. |

전체 옵션은 다음 명령으로 확인하세요.

```powershell
.\.venv\Scripts\python.exe -m site_capture.cli --help
```

Chrome에서 사용자 확인을 요청하면 직접 처리한 뒤 터미널에서 Enter를 누르세요. 창이 보이지 않는다면 `--headless`를 빼고 다시 실행하세요. Ctrl+C로 중단할 수 있습니다. CLI는 GUI 작업 이력에 등록되지 않으므로 중단 후에는 남은 키워드와 도메인을 직접 지정해야 합니다.

## 누락된 CSV 행 복구

CSV 파일을 열어 둔 프로그램을 닫고, 캡처할 때 지정한 출력 폴더를 사용하세요. 기본 다운로드 폴더를 사용했다면 `--output-dir`을 생략하세요.

```powershell
.\.venv\Scripts\python.exe -m site_capture.cli --retry-csv --output-dir "C:\Captures"
```

이 명령은 검색을 실행하지 않고 날짜별 `.csv-pending` 폴더의 복구 파일만 처리합니다. 복구·중복·실패 건수와 오류 내용을 확인하세요. **복구 0건은 GUI 작업 이력 DB에 대기 중인 기록이 없다는 뜻이 아닙니다.** DB 기록도 확인하려면 GUI의 **설정 → 누락된 CSV 기록 복구**를 사용하세요.

## 종료 코드

| 코드 | 의미 |
|---|---|
| `0` | 실행 또는 복구가 실패 없이 끝났습니다. 복구 대상이 없어도 0입니다. |
| `1` | 입력값 검증, 파일 접근, 브라우저 시작 등에서 실행 오류가 발생했습니다. |
| `2` | 검색 작업이나 CSV 기록·복구에 실패한 항목이 있습니다. 잘못된 명령줄 인자도 2를 반환할 수 있습니다. |
| `130` | 사용자가 Ctrl+C로 중단했습니다. |

[저장 및 복구 방식](TECHNICAL.md) · [사용자 안내로 돌아가기](../README.md)
