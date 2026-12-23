# Windows PC에서 GD-GCS 바로 이어서 개발하기

GitHub 저장소(`wefun135/wefun135-gd-gcs`)에 모든 커스텀 코드(`qgc-overlay/`, `bridge/`, `terrain/`, `build_windows.ps1`)가 올라가 있어 **Windows PC에서 10분 세팅 후 20~60초 증분 빌드**로 바로 이어서 개발할 수 있습니다.

## 1. 최초 1회 필수 도구 설치 (PowerShell)
- **Visual Studio 2022 Build Tools** (`C++를 사용한 데스크톱 개발` 워크로드 체크)
- **Git**, **CMake**, **Ninja**, **Python 3.12**:
  ```powershell
  winget install Git.Git Kitware.CMake Ninja-build.Ninja Python.Python.3.12
  ```
- **Qt 6.10.1 (`msvc2022_64`)** — `aqtinstall`로 한 줄 설치:
  ```powershell
  py -3.12 -m pip install aqtinstall
  py -3.12 -m aqt install-qt windows desktop 6.10.1 win64_msvc2022_64 `
    -O C:\Qt `
    -m qtgraphs qtlocation qtpositioning qtspeech qtmultimedia qtserialport qtimageformats qtshadertools qtconnectivity qtquick3d qtsensors qtscxml qtwebsockets qthttpserver
  ```

## 2. 저장소 클론 & 첫 빌드 (Developer PowerShell for VS 2022)
```powershell
git clone https://github.com/wefun135/wefun135-gd-gcs.git
cd wefun135-gd-gcs
.\build_windows.ps1 -QtPrefix "C:\Qt\6.10.1\msvc2022_64"
```
- `build_windows.ps1`이 자동으로:
  1. `qgroundcontrol` (`Stable_V5.1`) 클론
  2. `qgc-overlay\` 덮어쓰기 (이름/아이콘/짐벌 UI/라이다 HUD/1~3호기 버튼/줌 제한)
  3. `GD-GCS.exe` 컴파일 + `windeployqt`
  4. `bridge\bridge.exe` PyInstaller 빌드
  5. `terrain\` 복사 → **`dist\GD-GCS-Windows\GD-GCS.exe`** 완성!

> SSH 데이터링크 전환을 사용할 경우 `dist\GD-GCS-Windows\bridge\config.json`의 `"password": ""`에 비밀번호를 입력해 주세요.

## 3. UI/코드 수정 후 빠른 증분 빌드 (20~60초)
수정할 파일은 `qgc-overlay\` 안의 파일을 고친 뒤 아래 한 줄만 다시 실행하면 됩니다:
```powershell
.\build_windows.ps1 -QtPrefix "C:\Qt\6.10.1\msvc2022_64" -SkipBridgeBuild
```
(브릿지 `bridge\bridge.py`까지 바꾼 경우에만 `-SkipBridgeBuild`를 빼세요.)

## 4. Mac ↔ Windows 작업 동기화
```powershell
# 작업 끝나고 올리기
git add -A && git commit -m "변경 내용" && git push

# 다른 PC에서 이어받기
git pull
```
