# Site Capture 기술 문서

[사용자 안내](../README.md) · [CLI 사용법](CLI.md) · [GUI 디자인 기준](DESIGN.md)

## 실행 구조

| 코드 | 역할 |
|---|---|
| [app.py](../site_capture/app.py), [gui/](../site_capture/gui/) | Qt 앱 시작, 단일 실행 잠금, 작업 스레드 및 화면 관리 |
| [cli.py](../site_capture/cli.py) | 명령줄 입력과 종료 코드 처리 |
| [runner.py](../site_capture/runner.py), [execution.py](../site_capture/execution.py) | 작업 순서, 재시도, 일시정지, 중단, 사용자 확인 |
| [chrome.py](../site_capture/chrome.py), [cdp.py](../site_capture/cdp.py) | 전용 프로필로 Chrome 실행 및 Chrome DevTools Protocol(CDP) 통신 |
| [google.py](../site_capture/google.py) | 검색창 제어, 페이지 상태 판별, 캡처 영역 계산 |
| [paths.py](../site_capture/paths.py), [capture.py](../site_capture/capture.py) | 파일명 선택, PNG 검증, PNG·JSON 저장과 복구 |
| [persistence/](../site_capture/persistence/), [manifest.py](../site_capture/manifest.py) | SQLite 작업 이력, 일별 CSV 기록 및 복구 |

### 입력과 작업 제어

[키워드 처리](../site_capture/keyword_io.py)는 유니코드 NFKC 정규화와 공백 정리를 거쳐 빈 값, 큰따옴표와 공백만 있는 값, 중복을 제외합니다. [도메인 처리](../site_capture/query.py)는 소문자 변환과 IDNA 인코딩을 거쳐 형식과 중복을 검사합니다. 각 키워드에 대해 등록된 도메인 순서로 검색합니다.

일시정지 상태를 알리는 콜백과 DB 기록은 제어 잠금 밖에서 실행합니다. 일시정지 시간은 작업 간 대기와 페이지·CDP 제한시간에서 제외합니다. CAPTCHA나 동의 화면에서 일시정지했다면 재개 후 확인을 계속 기다립니다. 확인 신호가 이미 도착했다면 페이지 상태를 다시 검사합니다.

일반적인 캡처 오류는 기본적으로 한 번 재시도합니다. Chrome 연결이 끊기면 현재 항목에서 한 번까지 브라우저를 다시 열고 검색을 시작합니다. 재실행에 실패하거나 다시 연결이 끊기면 남은 작업을 중단합니다. GUI에서 실패 항목을 다시 실행할 때는 각 항목의 실행이 시작될 때까지 이전 실패 사유를 보존합니다.

## 캡처 검증

1. 검색 결과 또는 결과 없음 상태를 확인하고, 검색창을 포함한 영역이 안정될 때까지 기다립니다. 기본 결과 영역을 찾지 못하면 결과 카드로 하단 위치를 추정합니다.
2. 캡처 직전과 직후에 URL의 `q` 값과 화면의 검색창 값이 요청 검색식과 일치하는지 확인합니다. 허용된 주소는 `google.com`, `www.google.com`, `google.co.kr`, `www.google.co.kr`의 HTTPS `/search` 경로입니다.
3. 두 시점의 호스트, 경로, 검색 옵션, URL 프래그먼트, 결과 상태를 비교합니다. 페이지 번호·언어·필터 등 결과에 영향을 주는 값이 바뀌면 해당 이미지를 저장하지 않습니다. CAPTCHA나 동의 화면을 감지하면 창이 있는 모드에서 사용자 확인 후 영역을 다시 계산하고 캡처합니다.
4. PNG 시그니처, IHDR, 크기와 IEND를 확인한 뒤 Qt로 디코딩합니다. 실제 크기와 헤더가 일치하면 PNG 바이트의 SHA-256을 계산합니다.

URL 비교에서 `ei`, `ved`, `sxsrf`, `sca_esv`, `sca_upv`, `gclid`, `dclid`, `fbclid`와 `utm_`으로 시작하는 매개변수는 제외합니다. 서로 다른 이름의 매개변수 순서는 무시합니다. 같은 이름이 반복되면 값의 순서를 유지하고, 알 수 없는 옵션도 비교합니다. 단독 `start=0`은 첫 페이지 기본값과 동일하게 처리합니다.

## 저장과 강제 종료 복구

기본 경로는 `저장 폴더/YYYY-MM-DD/도메인/YYYY-MM-DD_키워드.png`입니다. Windows에서 사용할 수 없는 파일명 문자를 치환합니다. `a/b`와 `a:b`처럼 서로 다른 입력이 같은 파일명이 되면 번호를 붙여 구분합니다.

| 설정 | 기존 파일 처리 |
|---|---|
| 덮어쓰기 꺼짐 | PNG나 JSON이 이미 있으면 사용 가능한 다음 번호를 찾습니다. |
| 덮어쓰기 켜짐, JSON 저장 켜짐 | 기존 PNG와 JSON이 모두 있고 JSON의 키워드·도메인·검색식이 일치할 때 해당 쌍을 교체합니다. |
| 덮어쓰기 켜짐, JSON 저장 꺼짐 | 도메인·키워드·검색식에서 계산한 12자리 해시를 파일명에 붙입니다. 기존 JSON과 충돌하는 경로는 피합니다. |

같은 실행에서 이미 저장한 경로는 다시 사용하지 않습니다. 파일명에 붙는 식별용 해시와 PNG 내용의 SHA-256은 용도가 다릅니다.

PNG와 JSON을 함께 저장할 때는 대상 파일을 잠그고, 같은 폴더의 `*.png.capture-txn` 디렉터리에 새 파일과 이전 JSON 또는 이전 JSON이 없다는 표시를 준비합니다. 준비가 끝나면 JSON을 먼저 교체하고 PNG를 마지막에 교체합니다.

- **PNG 교체 전 중단** 시 기존 PNG를 유지하고, 이미 교체된 JSON은 이전 상태로 되돌립니다.
- **PNG 교체 후 중단** 시 새 파일 쌍을 유지하고 임시 기록을 정리합니다.

GUI가 재개할 작업의 저장 폴더를 확인할 때와 GUI·CLI가 해당 폴더에서 캡처를 시작할 때 복구 기록을 검사합니다. 기록이 없는 과거 파일은 자동 복원할 수 없습니다. 복구에 실패하면 로그를 확인하고 `.capture-txn` 폴더를 보존하세요.

## 작업 이력과 버전 호환성

GUI는 `%LOCALAPPDATA%\SiteCapture\data\jobs.db`에 실행 설정, 작업 상태, 저장 경로, 실패 사유를 기록합니다. 비정상 종료로 실행 중이던 항목은 다음 시작 시 대기 상태로 돌립니다. 재개 창은 미완료 항목이 있는 가장 최근 작업을 대상으로 합니다. CLI는 이 DB에 작업 이력을 남기지 않습니다.

**현재 DB 스키마는 버전 3입니다.** GUI가 기존 이력을 처음 열 때 지원하는 이전 스키마를 갱신합니다. 현재 코드는 더 높은 버전의 DB를 거부하지만, 구버전이 모두 같은 검사를 하지는 않습니다. 예를 들어 `5f3b404`의 버전 2 코드는 버전 3 DB를 열고 버전 표시를 2로 덮어쓸 수 있습니다. 이 동작은 정상적인 하위 버전 변환을 보장하지 않습니다.

업데이트 전 GUI를 종료하고 `data` 폴더 전체를 별도 위치에 복사하세요. 구버전으로 돌아가야 한다면 갱신된 DB를 그대로 열지 말고, 최신 작업 이력을 따로 보관한 뒤 구버전과 함께 사용하던 백업을 사용하세요.

## CSV 기록과 복구 범위

GUI는 작업의 성공·실패 상태와 CSV에 쓸 행을 같은 SQLite 트랜잭션에 저장합니다. 일별 `results.csv`에 기록하고 디스크에 반영한 뒤 `csv_outbox`에서 해당 행을 제거합니다. CSV 쓰기가 실패하면 GUI와 CLI 모두 가능한 경우 날짜 폴더 아래 `.csv-pending`에 행을 JSON 파일로 보관합니다.

| 복구 경로 | 확인하는 대상 |
|---|---|
| GUI 시작 시 | DB에 대기 행이 있는 각 출력 폴더의 DB 기록과 복구 파일. 이미 완료된 작업도 포함합니다. |
| GUI 설정에서 수동 복구 | 선택한 출력 폴더의 DB 기록과 복구 파일 |
| CLI `--retry-csv` | 지정한 출력 폴더 아래의 `.csv-pending/*.json` 파일만 확인합니다. |

복구할 때는 기존 CSV의 모든 열이 일치하는 행을 중복으로 처리합니다. 손상된 복구 파일은 보존하고 다른 파일을 계속 처리합니다. 기존 CSV의 헤더나 열 개수가 잘못되면 해당 날짜의 기록을 보류합니다. 대기 기록이 없는 행을 PNG에서 재생성하지는 않습니다.

일반 실행 로그는 GUI의 **로그** 탭 또는 CLI 터미널에 표시됩니다. GUI에서 처리되지 않은 예외는 `%LOCALAPPDATA%\SiteCapture\logs\error_YYYYMMDD_HHMMSS.log`에 기록됩니다.

## Windows 빌드와 테스트

[소스 코드 설치](../README.md)를 마친 뒤 프로젝트 폴더에서 PowerShell로 실행하세요.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[build]"
```

[빌드 스크립트](../build_exe.bat)는 두 가지 배포 방식을 지원합니다. 원하는 방식의 명령 하나를 실행하세요.

| 배포 방식 | PowerShell 명령 | 다른 PC에 복사할 항목 |
|---|---|---|
| 단일 EXE | `.\build_exe.bat --onefile` | `dist\SiteCapture.exe` 파일 하나 |
| 폴더형 (기본값) | `.\build_exe.bat` | `dist\SiteCapture\` 폴더 전체 |

두 방식 모두 PyInstaller로 Python을 포함해 패키징하고, 빌드 직후 `SiteCapture.exe --check-install`로 내장 글꼴을 확인합니다. 등록된 글꼴 이름은 환경에 따라 `A2Z` 또는 `A2Z 4`일 수 있습니다. 대상 PC에도 Chrome 또는 Chromium이 필요합니다.

단위 테스트는 Python 표준 `unittest`로 실행합니다.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

오프라인 통합 테스트는 설치된 Chrome과 로컬 HTML로 검색창 입력, 결과 영역 탐지, PNG 캡처와 메타데이터를 검증합니다. 실제 Google 페이지 구조와 CAPTCHA 동작은 이 테스트의 검증 범위에 포함되지 않습니다.

```powershell
.\.venv\Scripts\python.exe tests\integration_local_cdp.py
```
