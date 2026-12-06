# HCDS Paper Studio

**[Windows 64비트 다운로드 (ZIP)](https://github.com/HCDS-Lab-JEIU/HCDS-Paper-Studio/releases/latest/download/HCDS-Paper-Studio-Windows-x64.zip)** · [릴리스 정보 및 SHA-256 체크섬](https://github.com/HCDS-Lab-JEIU/HCDS-Paper-Studio/releases/latest)

**Python이나 LaTeX를 따로 설치할 필요가 없습니다.**

1. 위 ZIP을 내려받아 마우스 오른쪽 버튼으로 **모두 압축 풀기**를 선택하세요.
2. 풀린 폴더 안의 **`HCDS-Paper-Studio.exe`**를 더블클릭하세요. `_internal`, `tools`와 예제 폴더를 실행 파일과 함께 두세요.
3. 사인파 예제가 열리면 오른쪽 PDF를 확인하세요. **최초 실행 시 인터넷으로 LaTeX 패키지를 자동 다운로드하므로 몇 분 걸릴 수 있습니다.** 시간 초과가 표시되면 `F5`로 재시도하세요. `Ctrl+O`로 본인의 논문 폴더를 열 수 있습니다.

이전에 받은 패키지는 재사용합니다. 다른 논문에 새 패키지가 필요하면 인터넷에 연결하세요.

에이전트·자동 교정에는 별도로 설치한 [Codex CLI](https://github.com/openai/codex)와 로그인이, Git·Overleaf 게시에는 [Git](https://git-scm.com/download/win)과 원격 인증이 필요합니다. 편집과 PDF 출력에는 둘 다 필요 없습니다.

배포본은 코드 서명되지 않았습니다. 조직 정책으로 실행이 차단되면 관리자에게 확인하세요. [Qt·PySide LGPLv3 및 외부 구성요소 소스](packaging/THIRD-PARTY.md)

[HCDS Lab · JEIU](https://github.com/HCDS-Lab-JEIU)에서 여러 파일로 나뉜 LaTeX 논문을 편집하고 검토하기 위한 Windows 데스크톱 앱입니다. 왼쪽에서 소스를 열고, 오른쪽에서 PDF·파일 연결 그래프·논문 에이전트를 전환합니다. 원고는 로컬에 저장하며, 원할 때 연결된 Git 또는 Overleaf 프로젝트에 게시할 수 있습니다.

[사인파 예제 따라 하기](#사인파-예제-따라-하기) · [모델과 추론 설정](#codex-모델과-추론-수준) · [화면별 사용법](docs/user-guide/README.md) · [소스로 실행하기](#설치와-실행) · [MIT 라이선스](LICENSE)

[![HCDS Paper Studio에서 사인파 예제의 소스와 PDF를 나란히 연 화면](docs/images/editor.png)](docs/images/editor.png)

## 설치와 실행

**Windows 배포본 사용자는 이 단계를 건너뛰세요.** 업데이트할 때는 새 ZIP을 다른 폴더에 풀고 기존 논문을 여세요. 같은 위치의 논문은 기존 대화와 설정을 이어서 사용합니다.

아래는 개발자가 소스 코드에서 실행하는 방법입니다. Windows 64비트와 Python 3.11 기준입니다. 배포용 ZIP을 직접 만들려면 [Windows 패키징 안내](packaging/README.md)를 참고하세요.

| 준비할 도구 | 사용 목적 |
| --- | --- |
| [Python](https://www.python.org/downloads/windows/) | 앱 실행. Python 패키지는 `requirements.txt`로 설치합니다. |
| [Tectonic](https://github.com/tectonic-typesetting/tectonic/releases) | PDF 생성. Windows 실행 파일을 내려받아 압축을 풀고 `tectonic.exe`가 있는 폴더를 PATH에 추가하세요. |
| [Git for Windows](https://git-scm.com/download/win) | 저장소 복제와 논문 게시. 게시에는 원격 인증도 필요합니다. |
| [Codex CLI](https://github.com/openai/codex) | 선택 사항. 에이전트와 글쓰기 제안을 쓸 때만 설치하고 로그인하세요. |

PowerShell에서 다음을 실행하세요. 이미 사용하는 Python 환경이 있다면 첫 번째 `$env:HCDS_PYTHON` 값에 해당 환경의 `python.exe` 절대 경로를 지정하세요.

```powershell
git clone https://github.com/HCDS-Lab-JEIU/HCDS-Paper-Studio.git
cd HCDS-Paper-Studio
$env:HCDS_PYTHON = (py -3.11 -c "import sys; print(sys.executable)")
& $env:HCDS_PYTHON -m pip install -r requirements.txt
tectonic --version
.\HCDS-Paper-Studio.cmd
```

- **AI 기능**을 켜려면 같은 계정에서 `codex login` 후 `codex login status`로 확인하세요. 앱은 이미지 입력과 구조화된 출력을 지원하는 Codex CLI를 호출합니다. 편집과 PDF 출력에는 Codex 로그인이 필요 없습니다.
- **더블클릭으로 실행**하려면 앱 폴더의 `python.local.txt`에 사용할 `python.exe` 경로 한 줄을 따옴표 없이 저장하세요. 실행기는 `HCDS_PYTHON`, `python.local.txt`, PATH 순서로 Python을 찾습니다.
- **콘솔 창을 숨기려면** `.\build-launcher.cmd`를 실행하세요. Windows .NET Framework의 C# 컴파일러로 `HCDS-Paper-Studio.exe`를 만듭니다. 실행 파일은 소스와 같은 폴더에 두고 설치한 Python 환경을 유지하세요.
- **PATH에서 도구를 찾지 못하면** 앱 폴더에 `tools.txt`를 만들고 첫 줄에 `tectonic.exe`, 두 번째 줄에 `codex.exe`의 절대 경로를 쓰세요. 두 설정 파일에는 토큰이나 비밀번호를 넣지 마세요.

## 사인파 예제 따라 하기

처음 실행하면 [The Geometry of Sound](The%20Geometry%20of%20Sound/main.tex)가 열립니다. **최근 프로젝트 → 예제 열기**로 다시 열 수 있습니다. 수정본을 보관하려면 예제 폴더를 앱 저장소 밖에 복사하고 **폴더 열기**로 복사본을 여세요.

| 화면 | 해볼 작업 | 확인할 결과 |
| --- | --- | --- |
| [PDF 미리보기](docs/user-guide/README.md#편집과-pdf-미리보기) · `Ctrl+1` | `main.tex`에서 `444 Hz`를 `446 Hz`로, `four`를 `six`로 바꿉니다. | 저장 전에도 본문의 맥놀이 횟수가 초당 6회로 바뀝니다. 그림은 시간 눈금이 없는 도식이라 그대로입니다. |
| [소스 그래프](docs/user-guide/README.md#소스-그래프) · `Ctrl+2` | 메인 문서에 연결된 `wave.tex` 카드를 누릅니다. | 파형을 그리는 LaTeX 명령과 Figure 1의 캡션·라벨로 이동할 수 있습니다. |
| [에이전트](docs/user-guide/README.md#에이전트와-figure-1) · `Ctrl+3` | “Figure 1의 캡션이 본문 설명과 일치해?”라고 입력하고 **자료 확인**을 누릅니다. | 그림·캡션·본문 언급과 전송할 소스를 볼 수 있습니다. 이 그림은 LaTeX로 그려서 PDF 한 쪽 전체를 보내기 전에 확인을 받습니다. |

전송 범위를 확인하고 **보내기**를 누르세요. 답변을 검토한 뒤 `Ctrl+S`로 원고를 저장하고 **PDF 내보내기**를 선택합니다. 첫 컴파일 때는 패키지 다운로드에 인터넷 연결이 필요할 수 있습니다.

## Codex 모델과 추론 수준

`Ctrl+,`를 누르거나 하단 상태 표시줄의 모델 이름을 클릭하세요. 모델을 검색하고 추론 수준을 선택한 뒤 **적용**을 누릅니다. 예를 들어 목록에 Astra가 있고 Ultra를 지원하면 두 옵션을 함께 선택할 수 있습니다.

<a href="docs/images/models.png"><img src="docs/images/models.png" width="480" alt="Astra 모델과 Ultra 추론 수준을 선택한 설정창"></a>

초기값은 **Codex 기본 모델 · Low**입니다. 선택값은 다음 AI 요청부터 모든 논문에 적용되고, 앱을 다시 열어도 유지됩니다. [목록 새로고침과 모델 ID 직접 입력 방법](docs/user-guide/README.md#codex-모델과-추론-수준)도 확인하세요.

## 변경 검토와 호버 번역

제안을 적용하면 TeX 편집기에서 추가·수정 구간은 노란색, 삭제한 위치의 줄은 연분홍색으로 표시됩니다. **변경 검토**에서 전후 내용을 비교하고 항목별로 **확정**하거나 **되돌리기**를 누르세요. `Ctrl+S`로 저장한 파일을 같은 경로에서 다시 열면 앱을 재시작해도 미확정 항목을 이어서 검토할 수 있습니다.

![사인파 예제에서 두 음의 진폭을 설명하는 문장의 변경 전후와 검토 버튼](docs/images/review.png)

편집기 위 **호버 번역 꺼짐**에서 언어를 선택하고 표시된 구간에 마우스를 올리세요. 해당 구간만 Codex로 보내며 번역문은 원고에 삽입되지 않습니다. 아래는 공개 예제에 가상 응답을 사용한 화면입니다.

![노란색으로 표시된 영어 문장 위에 변경 전 문장과 한국어 번역이 나타난 화면](docs/images/hover.png)

[예제로 따라 하기와 원문이 달라졌을 때의 처리](docs/user-guide/README.md#변경-검토와-호버-번역)

## 실제 원고 작업

- [영문 교정·한영 번역·다음 문장](docs/user-guide/README.md#글쓰기-도구) — 자동 제안은 기본적으로 꺼져 있습니다. `Ctrl+Space`로 다음 문장을 요청하고 `Tab`으로 검토·적용합니다.
- [이미지와 대화 기록](docs/user-guide/README.md#이미지와-대화-기록) — `Figure 1`은 논문 그림, `#1`은 대화의 첫 첨부입니다. 같은 대화에서는 이전 그림을 다시 참고할 수 있습니다.
- [Git·Overleaf 게시](docs/user-guide/README.md#git과-overleaf-게시) — 앱과 별도인 논문 저장소에서 원격·브랜치와 파일을 확인합니다. 전체 컴파일과 변경 검토를 거쳐 승인한 파일만 게시합니다.

## 데이터와 전송 범위

미확정 변경의 전후 내용은 논문 폴더 밖의 로컬 앱 설정에 암호화 없이 보관합니다. 호버 번역은 기본적으로 꺼져 있으며 한 번 선택한 언어는 다음 실행에도 유지됩니다. 웹 이미지를 붙여넣거나 끌어놓으면 첨부를 위해 HTTPS 주소에서 이미지를 내려받을 수 있습니다.

자동 컴파일을 실행하므로 신뢰하는 논문 폴더만 여세요. **논문 전체 참고**를 켜면 에이전트 질문에 연결된 소스와 저장 전 수정도 포함됩니다. 같은 대화의 최근 메시지와 표시된 이전 그림도 Codex로 전송될 수 있습니다. 보내기 전에 범위와 그림을 확인하세요.

대화·첨부는 기존 설치와 호환되도록 `%LOCALAPPDATA%\Folio\chat.sqlite3`에 암호화 없이 저장합니다. 기존 Folio 사용자는 같은 위치의 논문을 열면 기록을 이어 쓸 수 있습니다. 공개 [agent.md](agent.md)에는 개발 원칙과 예제 대화만 담았습니다. 앱은 표시된 안내 구간을 에이전트 질문에 사용합니다.

## 개발과 테스트

최상위 `app.py`가 `folio/window.py`의 메인 창을 실행합니다.

| 폴더 | 담당 기능 |
| --- | --- |
| `folio/editor/` | TeX 편집기, 변경 검토와 호버 번역 |
| `folio/assistant/` | Codex 요청, 대화 기록과 첨부 이미지 |
| `folio/paper/` | 원고 분석, 그림, 참고문헌과 Overleaf 게시 |
| `folio/preview/` | 컴파일, PDF 읽기와 원문 위치 동기화 |
| `tests/` | 자동 테스트 |
| `scripts/` | 성능 측정 도구 |
| `packaging/` | Windows 실행기 소스와 아이콘 |

개발 도구는 저장소 최상위에서 모듈로 실행합니다. 예제 미리보기 성능을 측정하려면 Python에 `-m scripts.bench_preview`를 전달하세요.

```powershell
& $env:HCDS_PYTHON -m unittest discover
```

기본 테스트는 가상 원고와 임시 로컬 Git 저장소를 사용합니다. 실제 컴파일 테스트는 `FOLIO_TEST_TECTONIC=1`, ACM 문서 테스트는 `FOLIO_TEST_ACM=1`로 켭니다. `FOLIO_TEST_VISION=1`은 테스트 자료를 실제 Codex에 보내며 계정 사용량이 소모됩니다.

기여 전 [개발 지침](AGENTS.md)과 [공개 파일 목록](.gitignore)을 확인하세요. [MIT](LICENSE)는 이 저장소의 코드와 문서에 적용됩니다. 외부 도구와 패키지에는 각각의 라이선스가 적용됩니다.
