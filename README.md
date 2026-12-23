# GD-GCS (macOS) — ND401 Dedicated Ground Control Station

기존 **GIS-GCS** 디자인 폼팩터(컬러 팔레트 `#003A8C` / `#1E64C8` / `#4D94FF`, VWorld 무키 기본 위성지도, 우하단 EKF·진동 모니터)를 그대로 계승하고, **GD-GCS** 브랜딩과 **ND401 Viewpro A10T 브릿지(macOS 포팅)**를 통합한 QGroundControl v5.1 (Qt 6.10.1 + CMake) 커스텀 빌드입니다.

## 폴더 구조

```text
gd-gcs/
├── bridge/                  # ND401 Viewpro A10T / MAVLink / Datalink 브릿지 (macOS 포팅 v1.0.58-mac)
│   ├── bridge.py            # Viewpro 프로토콜, FC 모드 링크, SSH SSID 전환, DEM 지형, pygame 입력
│   ├── config.json          # A10T/FC/신호링크/HZY휠/TX15·TX12 설정
│   ├── run_bridge.sh        # .venv Python 3.12 실행 래퍼
│   └── .venv/               # pymavlink, pygame, paramiko
├── terrain/                 # 한반도 1°×1° Copernicus DEM 타일 (.tdm 35개 + index.json)
└── qgroundcontrol/          # QGC Stable_V5.1 + GD-GCS custom 오버레이
    └── custom/
        ├── cmake/CustomOverrides.cmake   # GD-GCS 이름, 번들 ID, 아이콘
        ├── res/Images/GDGCSLogo.{svg,png}
        ├── res/icons/gd_gcs.icns
        └── src/
            ├── CustomPlugin.{h,cc}       # GD-GCS 테마 및 BridgeManager 라이프사이클
            └── BridgeManager.{h,cc}      # 브릿지 자동 실행/재시작/SSID 전환/안전 종료
```

## 빌드

```bash
cd qgroundcontrol
cmake -B build -S . -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH=/Users/wonkim/Qt/6.10.1/macos \
  -DQGC_CUSTOM_DIR=custom \
  -DCPM_SOURCE_CACHE="$(pwd)/.cache/CPM"
cmake --build build --parallel
```

## 브릿지 단독 점검

```bash
./bridge/run_bridge.sh --selftest
```

## Windows 빌드 (`GD-GCS.exe`)

### 방법 1: Windows PC에서 직접 빌드
Qt 6.10+ (MSVC 2022) + Visual Studio Build Tools + CMake + Ninja + Python 3.12 환경에서 PowerShell로 실행합니다.

```powershell
# bridge.exe + GD-GCS.exe + terrain 일괄 패키징
.\build_windows.ps1 -QtPrefix "C:\Qt\6.10.1\msvc2022_64"
```

결과물은 `dist\GD-GCS-Windows\GD-GCS.exe` (내부 `bridge\bridge.exe`, `terrain\` 포함)로 생성됩니다.
브릿지만 따로 빌드할 경우 `bridge\build_bridge_windows.bat`를 실행하세요.

### 방법 2: GitHub Actions 클라우드 빌드 (Windows PC 불필요)
`.github/workflows/build-gd-gcs-windows.yml`이 이미 포함되어 있습니다. GitHub 저장소에 푸시하면 `GD-GCS-Windows` 아티팩트를 자동으로 내려받을 수 있습니다. (보안상 `bridge/config.json`은 제외되며, `bridge/config.example.json`이 대신 포함됩니다. 다운로드 후 데이터링크 SSH 비밀번호를 입력하세요.)

