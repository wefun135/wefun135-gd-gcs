<div align="center">

# 🚁 GD-GCS
### *The Ground Control Station That Actually Connects.*

**QGroundControl `Stable_V5.1`** 기반 **ND401 전용 차세대 지상국 (macOS / Windows)**  
> *"예전엔 짐벌 안 되면 재부팅, 영상 안 뜨면 기도, 연결 끊기면 커피 한 잔 했습니다. 이제는 그냥 됩니다."*

![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Windows-003A8C?style=for-the-badge)
![Qt](https://img.shields.io/badge/Qt-6.10.1-41CD52?style=for-the-badge&logo=qt&logoColor=white)
![Bridge](https://img.shields.io/badge/ND401%20Bridge-v1.0.58-1E64C8?style=for-the-badge)
![Drones](https://img.shields.io/badge/Multi--Drone-Up%20to%203x-4D94FF?style=for-the-badge)
![LiDAR](https://img.shields.io/badge/Front%20LiDAR-10Hz%20%2F%2020Hz%20UI-2ECC71?style=for-the-badge)

</div>

---

## 🤔 왜 만들었나요?

원본 **ND401 GCS**는 훌륭했지만… 현장에서 쓰다 보면 소소한(?) 애로사항이 있었습니다.

- **Windows 전용** — 맥 들고 나가면 할 수 있는 게 구경뿐.
- **수동 연결의 추억** — `"연결 끊김"` 바라보며 기체 켜졌는지 감으로 찾기.
- **짐벌 제어의 미학** — 줌 눌렀더니 조용, 팝업끼리 겹침, 아이콘은 저 멀리 배터리 옆 구석.
- **라이다 반응속도** — 장애물이 다가오는데 화면은 여유롭게 `1초`마다 생각 중.

그래서 **QGroundControl `Stable_V5.1`** 위에 ND401 브릿지(`bridge/bridge.py`)를 통째로 다듬어 올리고,  
**macOS + Windows 공용 `GD-GCS`**로 진화시켰습니다.

---

## ⚡ Before vs After

| 항목 | 예전 (원본 ND401 GCS + `bridge.exe`) | 지금 (**GD-GCS**) |
|---|---|---|
| **지원 OS** | Windows Only (맥은 관전자) | **macOS Universal + Windows x64** (GitHub Actions 자동 빌드) |
| **기체 연결** | `"연결 끊김"` 보며 수동 접속 | **`1호기 / 2호기 / 3호기` 원클릭**, **자동 탐색**, **3대 동시 연결(`--multi`)** + `SYSID 중복` 경고 |
| **무선 SSID / 영상** | 수동 전환, 가끔 이전 기체 영상 출몰 | 신호 센 `GIS_TOP_DRONE*` **자동 접속**, `0.4s` 빠른 탐색, 시작/전환 시 **이전 RTSP 주소 초기화** 후 새 주소 자동 푸시 |
| **짐벌 UI** | 우측 끝 배터리 옆 구석 | **비행모드 바로 오른쪽 승진** + 깔끔한 **`조종 \| 설정` 탭 패널** (팝업 겹침 해결) |
| **짐벌 / 카메라 제어** | 일부 명령/인코딩 누락, 묵묵부답 줌 | **`1001` 제어권 소유자 추적**, **`% / Step` 줌 (`speed=4`)**, 트래킹·카메라 **즉시 ACK**, **20Hz 각도 갱신** |
| **전방 라이다** | 기본 화면만 존재, UI 갱신 `1Hz` | **DJI 스타일 3단 아크 HUD (`10m` 이내 자동 등장)**, FC에 **`10Hz` 자동 요청 + `20Hz` UI 갱신**, 중복 빨간 오버레이 제거 |
| **지도 줌** | 지구 밖 ~ 원자 단위까지 무한 스크롤 | **`5m ~ 100km` 스마트 제한** (팝업 대신 얌전한 인라인 알림) |
| **비행모드 메뉴** | 안 쓰는 모드까지 총출동 | 수동·스테빌·아크로·오프보드·포지션 슬로우 **5종 깔끔 숨김** |
| **대기 화면** | 기본 QGC 로고 | **블랙 GIS 대기 로고** (`NoVideoBackground.jpg`) |
| **기체 없을 때** | 테스트 불가 | **`sim_drone.py`** 가상 기체 + A10T 짐벌 + TFmini Plus 라이다 |

---

## 🏗️ 아키텍처 (이게 다 알아서 돌아갑니다)

```mermaid
flowchart LR
    GCS["GD-GCS<br/>(QGC v5.1 / UDP :14550)"] <-->|"MAVLink"| BR["bridge.py<br/>(통역·중계·자동연결)"]
    BR <-->|"UDP :1472~1474"| FC["ND401 FC (1~3호기)<br/>192.168.50.35"]
    BR <-->|"TCP :2000 (Viewpro)"| GM["A10T 짐벌/카메라<br/>192.168.2.211~213"]
    BR <-->|"SSH / HTTP"| DL["무선 데이터링크<br/>192.168.2.171~172"]
    HID["휠 / 조종기<br/>(HZY, TX15, TX12)"] -->|"pygame"| BR
    DEM["오프라인 지형<br/>(한반도 DEM 35타일)"] --> BR
```

---

## 📁 폴더 구조

```text
wefun135-gd-gcs/
├── bridge/                         # ND401 Viewpro A10T / MAVLink / Datalink 브릿지
│   ├── bridge.py                   # Viewpro 프로토콜, FC 자동탐색, SSID 전환, DEM, pygame 입력
│   ├── sim_drone.py                # 가상 ND401 + A10T 짐벌 + TFmini Plus 전방 라이다 시뮬레이터
│   ├── config.example.json         # 설정 템플릿 (비밀번호 제외됨)
│   ├── run_bridge.sh               # macOS .venv 실행 래퍼
│   └── build_bridge_windows.bat    # Windows bridge.exe PyInstaller 빌드
├── terrain/                        # 한반도 1°×1° Copernicus DEM 타일 (.tdm 35개 + index.json)
├── qgc-overlay/                    # QGC Stable_V5.1 위에 덮어쓰는 GD-GCS 커스텀 오버레이
│   ├── custom/                     # GD-GCS 테마, 아이콘, BridgeManager, CustomPlugin
│   ├── resources/                  # 블랙 GIS 대기 로고 등 리소스
│   └── src/                        # 지도 제한, 짐벌 UI, DJI 라이다 HUD, 20Hz FactGroup 등
├── build_windows.ps1               # Windows 일괄 빌드 & GStreamer/Qt 배포 스크립트
├── WINDOWS_SETUP.md                # Windows 로컬 개발 환경 세팅 가이드
└── .github/workflows/              # GitHub Actions Windows 자동 빌드 워크플로우
```

---

## 🚀 빠른 시작

### 🪟 Windows (`GD-GCS.exe`)

**방법 1: 빌드 없이 바로 받기 (추천)**
1. 저장소의 **Actions** 탭 → 최신 성공 빌드에서 **`GD-GCS-Windows`** 아티팩트 다운로드
2. `bridge/config.example.json`을 `bridge/config.json`으로 복사한 뒤 **데이터링크 SSH 비밀번호 입력**
3. `GD-GCS.exe` 실행 → 브릿지도 알아서 같이 출근합니다.

**방법 2: Windows PC에서 직접 빌드**
Qt 6.10.1 (MSVC 2022) + Visual Studio Build Tools + CMake + Ninja + Python 3.12 환경에서 PowerShell로 실행합니다. ([WINDOWS_SETUP.md](WINDOWS_SETUP.md) 참고)

```powershell
.\build_windows.ps1 -QtPrefix "C:\Qt\6.10.1\msvc2022_64"
```

### 🍎 macOS (직접 빌드)

```bash
cd qgroundcontrol
cmake -B build -S . -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH=/Users/<YOU>/Qt/6.10.1/macos \
  -DQGC_CUSTOM_DIR=custom \
  -DCPM_SOURCE_CACHE="$(pwd)/.cache/CPM"
cmake --build build --parallel
```

### 🔍 브릿지 단독 점검 & 가상 기체 테스트

```bash
# 의존성 & Viewpro 프로토콜 셀프 테스트
./bridge/run_bridge.sh --selftest

# 실기체 없이 가상 1호기 + A10T 짐벌 + TFmini Plus 라이다 테스트
python3 bridge/sim_drone.py
```

---

## ⚠️ 사내 사용 시 주의사항

- `bridge/config.json`에는 **실제 SSH 비밀번호**가 들어갑니다. **절대 커밋하지 마세요.** (`.gitignore`로 차단되어 있습니다.)
- 3대 동시 연결(`--multi`) 시 각 기체 `MAV_SYS_ID`를 `1 / 2 / 3`으로 다르게 설정해야 지도에 분리 표시됩니다. 중복 시 브릿지가 `SYSID 중복` 경고를 띄웁니다.
- 버그나 아이디어는 **이슈 또는 사내 메신저**로 편하게 던져주세요. *(Star ⭐ 하나 눌러주시면 기능 하나 더 생길지도 모릅니다.)*

---

<div align="center">
Made with ☕ and mildly traumatized Wi-Fi logs at <b>GIS</b>.
</div>
