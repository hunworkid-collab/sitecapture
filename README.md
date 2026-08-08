# Site Capture

대량의 점검 키워드를 여러 도메인에서 반복 검색하고, 결과 화면을 증빙 이미지로 저장하는 Windows 로컬 프로그램입니다.

## 만든 이유

처음에는 점검할 키워드가 10개 정도였지만 어느새 100개를 넘었습니다. 키워드마다 Google `site:` 검색을 실행하고 결과 화면을 하나씩 저장하는 작업을 계속 손으로 하기에는 시간이 너무 많이 들었습니다.

Site Capture는 이 반복 업무를 줄이기 위해 만들었습니다. 키워드와 도메인을 입력하면 모든 조합을 순서대로 검색하고 결과 화면을 PNG로 저장합니다. 이 저장소는 해당 업무를 Codex와 함께 실제 도구로 옮긴 결과물입니다.

> 이 프로그램은 단어의 유해성을 판정하지 않습니다. 사용자가 지정한 키워드와 도메인의 검색 및 증빙 캡처를 자동화합니다.

## 주요 기능

- 키워드 × 도메인 조합을 Google `site:` 검색으로 일괄 실행
- 검색창과 검색 결과 영역을 PNG로 저장
- 작업별 진행 상태와 성공·실패 결과 표시
- 일시정지, 재개, 중단 및 비정상 종료 후 이어서 실행
- PNG 검증, SHA-256, JSON 메타데이터 및 일별 CSV 결과 기록
- ChromeDriver 없이 Chrome DevTools Protocol(CDP) 사용

동의 화면이나 CAPTCHA는 우회하지 않습니다. 이런 화면이 나타나면 Chrome에서 직접 처리한 뒤 프로그램의 `Chrome 처리 완료`를 누르면 됩니다.

## 빠른 시작

### 요구 환경

- Windows 10/11
- Python 3.11 이상
- Google Chrome 또는 Chromium

### 설치 및 실행

PowerShell에서 다음 명령을 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\run_gui.bat
```

이후에는 `run_gui.bat`만 실행하면 됩니다.

## 사용 방법

1. 키워드를 한 줄에 하나씩 입력합니다.
2. 검색할 도메인을 한 줄에 하나씩 입력합니다.
3. 처음에는 `테스트 실행`으로 키워드 하나가 정상적으로 저장되는지 확인합니다.
4. `전체 실행`을 누르면 모든 키워드와 도메인 조합을 순서대로 처리합니다.

```text
키워드
├─ 점검 단어 1
├─ 점검 단어 2
└─ 점검 단어 3

도메인
├─ example.com
└─ sub.example.com
```

작업 중에는 `일시정지`, `재개`, `중단`을 사용할 수 있습니다. 끝나지 않은 작업이 남아 있으면 다음 실행 때 이어서 할 것인지 묻습니다.

## CLI 사용

키워드 파일은 한 줄에 하나의 키워드를 넣은 TXT 파일입니다. UTF-8-SIG, UTF-8, CP949를 지원합니다.

```powershell
.\.venv\Scripts\python.exe -m site_capture.cli `
  --keyword-file .\keywords.txt `
  --domain example.com `
  --delay 5
```

`--domain`을 여러 번 사용하면 여러 도메인을 함께 처리할 수 있습니다. 전체 옵션은 다음 명령으로 확인합니다.

```powershell
.\.venv\Scripts\python.exe -m site_capture.cli --help
```

## 저장 결과

기본 출력 위치는 Windows 다운로드 폴더입니다.

```text
Downloads/
└─ YYYY-MM-DD/
   ├─ results.csv
   └─ example.com/
      ├─ YYYY-MM-DD_키워드.png
      └─ YYYY-MM-DD_키워드.json
```

작업 이력과 오류 로그는 다음 위치에 저장됩니다.

```text
%LOCALAPPDATA%\SiteCapture\data\jobs.db
%LOCALAPPDATA%\SiteCapture\logs\
```

## 프로젝트 구조

```text
site_capture/   프로그램 코드
tests/          자동화 테스트
docs/           설계 및 제3자 고지
run_gui.bat     GUI 실행
build_exe.bat   Windows 실행 파일 빌드
pyproject.toml  패키지 및 의존성 설정
```

## 빌드와 테스트

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[build]"
.\build_exe.bat
```

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 제한 사항

- Google `site:` 검색 결과는 해당 사이트의 전체 색인 목록을 보장하지 않습니다.
- Google 화면 구조가 바뀌면 캡처 영역 탐지가 실패할 수 있습니다.
- CAPTCHA나 동의 화면을 자동으로 우회하지 않습니다.
- 검색 요청은 Google로 전송되며, 사용자는 관련 정책과 이용 조건을 확인해야 합니다.

## 라이선스

코드는 [MIT License](LICENSE)로 배포합니다. 저작권 고지는 `Copyright (c) 2026 HUNHUN`입니다.

GUI에는 에이투지체(A2Z Regular)가 포함되어 있습니다. 자세한 내용은 [제3자 고지](docs/THIRD_PARTY_NOTICES.md)에서 확인할 수 있으며, UI 설계 기준은 [디자인 문서](docs/DESIGN.md)에 정리되어 있습니다.
