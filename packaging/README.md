# Windows x64 배포본 빌드

[완성된 ZIP을 실행하는 방법](../README.md)은 최상위 README에 있습니다. 아래는 릴리스 관리자를 위한 절차입니다. 소스용 `build-launcher.cmd`와 달리 이 빌드는 Python 런타임과 Tectonic을 포함합니다.

## 준비

1. 개인 파일이 없는 검토된 체크아웃에서 작업하세요. Windows x64 Python 3.11 환경의 실행 파일 경로를 PowerShell 변수 `$env:HCDS_PYTHON`에 지정하세요.
2. [Tectonic 0.17.0 Windows MSVC x64 ZIP](https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.17.0/tectonic-0.17.0-x86_64-pc-windows-msvc.zip)을 받으세요. ZIP의 SHA-256은 `f61ce51f0b0ade1015b7de7ef368541c5424e9756ecbd0d7af97d6d48030845f`입니다.
3. 루트의 `.release/tools/tectonic.exe`로 압축을 풀고, 같은 태그의 [LICENSE 원본](https://raw.githubusercontent.com/tectonic-typesetting/tectonic/tectonic%400.17.0/LICENSE)을 `.release/tools/licenses/TECTONIC-LICENSE.txt`로 저장하세요. 빌드 스크립트가 실행 파일과 라이선스 해시를 확인합니다.

## 빌드와 패키징

루트에서 다음 명령을 실행하세요. 기존 산출물과 섞이지 않도록 `.release/dist`가 비어 있는지 먼저 확인하세요.

```powershell
& $env:HCDS_PYTHON -m pip install PySide6==6.12.0 Pillow==11.3.0 pypdfium2==5.14.0 pyinstaller==6.22.3
& $env:HCDS_PYTHON packaging/build_windows.py build
& $env:HCDS_PYTHON packaging/build_windows.py pack
```

`build`는 `.release/dist/HCDS-Paper-Studio` 아래에 실행기와 교체 가능한 DLL, Tectonic, 공개 예제, 에이전트 안내문을 모읍니다. `pack`은 외부 구성요소의 라이선스를 모으고 `.release/HCDS-Paper-Studio-Windows-x64.zip`과 `.release/SHA256SUMS.txt`를 생성합니다.

최초 패키징 때는 외부 구성요소의 소스와 라이선스 파일을 내려받아 해시를 확인합니다. Qt 버전을 변경할 때는 [배포 고지와 소스 링크](THIRD-PARTY.md)와 `notices.py`도 갱신하세요. 빌드 산출물과 다운로드 캐시는 Git에 추가하지 마세요.

## 배포 전 검사

ZIP을 비어 있는 다른 폴더에 풀고, 그 안의 실행 파일과 같은 위치에서 **새 PowerShell 창**으로 검사하세요.

```powershell
$env:PATH = "$env:WINDIR\System32;$env:WINDIR"
$env:PYTHONHOME = $null
$env:PYTHONPATH = $null
$env:TECTONIC_CACHE_DIR = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
$p = Start-Process .\HCDS-Paper-Studio.exe -ArgumentList '--check-pdf','check.txt' -Wait -PassThru
Get-Content .\check.txt
$p.ExitCode
```

종료 코드 0은 예제 PDF를 렌더링하고 Figure 1과 에이전트 안내문을 확인했다는 뜻입니다. 검사 결과 파일은 덮어쓰지 않습니다. 네트워크 연결이 필요하며 개인 대화나 원고는 열지 않습니다.

테스트와 배포 파일 목록을 검토한 후 태그에 ZIP과 체크섬을 게시하세요. GitHub에서 ZIP을 다시 받아 `Get-FileHash -Algorithm SHA256`으로 확인하세요. README의 다운로드 링크를 유지하려면 릴리스의 ZIP 이름을 바꾸지 마세요.
