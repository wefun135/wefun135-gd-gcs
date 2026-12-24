#!/usr/bin/env python3
"""GD-GCS ND401 Viewpro A10T / MAVLink / Datalink Bridge (macOS port of v1.0.58).

Clean macOS-native implementation preserving the wire protocols, config schema,
and CLI interface used by the ND401 dedicated GCS bridge.exe (v1.0.58).
"""

from __future__ import annotations

import base64
import errno
import faulthandler
import hashlib
import http.client
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import os
import re
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import zlib
from collections import Counter, deque

VERSION = "1.0.58-mac"

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# --- Paths -------------------------------------------------------------------
BASE_DIR = (
    os.path.dirname(sys.executable)
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__))
)


def _writable(directory: str) -> bool:
    try:
        os.makedirs(directory, exist_ok=True)
        probe = os.path.join(directory, ".write_test")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.remove(probe)
        return True
    except OSError:
        return False


def _default_log_dir() -> str:
    if _writable(BASE_DIR):
        return BASE_DIR
    if sys.platform == "darwin":
        d = os.path.expanduser("~/Library/Logs/GD-GCS/bridge")
    else:
        d = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "GD-GCS", "bridge")
    os.makedirs(d, exist_ok=True)
    return d


def _find_dem_dir() -> str:
    candidates = [
        os.path.join(BASE_DIR, "terrain"),
        os.path.join(os.path.dirname(BASE_DIR), "terrain"),
        os.path.join(BASE_DIR, "dem"),
    ]
    for c in candidates:
        if os.path.isfile(os.path.join(c, "index.json")):
            return c
    return candidates[1]


LOG_DIR = _default_log_dir()
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
LOG_PATH = os.path.join(LOG_DIR, "bridge.log")
CRASH_PATH = os.path.join(LOG_DIR, "crash.log")
DEM_DIR = _find_dem_dir()

# --- Protocol constants (matching bridge.exe v1.0.58) -------------------------
FID_U = 0x01
FID_V = 0x02
FID_HB = 0x10
FID_A1 = 0x1A
FID_C1 = 0x1C
FID_E1 = 0x1E
FID_ZOOM_AXIS = 0x30
FID_E2_COMBO = 0x31
FID_STATUS = 0x40
FID_M_AHRS = 0xB1

FRAME_NAMES = {
    0x40: "상태",
    0x00: "ACK",
    0x02: "OSD조회응답",
    0xB1: "M(AHRS)",
    0x41: "상태확장",
    0x92: "버전",
    0xAC: "카메라정보",
    0xF3: "추적상태",
}

U_SET_OSD1 = 5
U_SET_OSD2 = 7
U_QUERY_OSD = 133
OSD1_HIDE_ALL = 1
OSD1_GPS_HIDE = 16
OSD2_SAVE = 1
OSD2_MGRS = 8

TILT_DOWN_LIMIT_DEG = 85.0
GOTO_KP = 1.5
GOTO_MAX_RATE_DPS = 40.0
GOTO_TOLERANCE_DEG = 1.5
GOTO_TIMEOUT_S = 8.0
DIVERGE_MARGIN_DEG = 5.0
DIVERGE_TICKS = 5

ZOOM_RESET_MIN_S = 1.5
ZOOM_RESET_TIMEOUT_S = 10.0
ZOOM_RESET_RESEND_S = 0.2

HOLD_SETTLE_S = 1.0
HOLD_KP = 0.5
HOLD_MIN_RATE_DPS = 0.1
HOLD_TICKS = 3
HOLD_GIVEUP_DEG = 10.0
HOLD_DIVERGE_DEG = 1.5
HOLD_MIN_PITCH_DEG = -80.0
HOLD_ATT_MAX_AGE_S = 1.0
HOLD_VEHICLE_RATE_DPS = 5.0
HOLD_REREF_DEG = 3.0
HOLD_STATUS_TIMEOUT_S = 0.7

PITCH_MODE_HOME = 23
PITCH_MODE_LOOKDOWN90 = 18
PITCH_MODE_DWELL_S = 3.0

ZOOM_MAX_RATIO = 10.0
ZOOM_RAMP_TIME_S = 6.0
EO_DZOOM_MAX_RATIO = 4.0
EO_DZOOM_RAMP_TIME_S = 6.0
ZOOM_AXIS_CENTER = 64
ZOOM_AXIS_AMPLITUDE = 40

CMD_STOP_ZOOM_FOCUS = 1
CMD_ZOOM_OUT = 8
CMD_ZOOM_IN = 9
CMD_EO_DZOOM_IN = 49
CMD_EO_DZOOM_OUT = 50
CMD2_EO_DZOOM_ON = 6
CMD2_EO_DZOOM_OFF = 7
CMD2_EO_SET_MAX_DZOOM = 8
CMD_TAKE_PICTURE = 19
CMD_REC_START = 20
CMD_REC_STOP = 21
CMD_AUTOFOCUS = 25
CMD_IR_DZOOM_STOP = 60
CMD_IR_DZOOM_IN = 61
CMD_IR_DZOOM_OUT = 62

SENSOR_EO1 = 1
SENSOR_IR = 2
SENSOR_EO1_IR_PIP = 3
SENSOR_IR_EO1_PIP = 4

E1_CMD_STOP_TRACK = 1
E1_CMD_START_TRACK = 3
E2_TRACK_POINT = 10
E2_RECT_TOPLEFT = 11
E2_RECT_BOTTOMRIGHT = 12

CAMERA_COMPID_OFFSET = 99
RADIO_RSSI_WARN_DBM = -90
QGC_ZOOM_TIMEOUT_S = 0.7


def _px4_mode(main: int, sub: int = 0) -> int:
    return (main << 16) | (sub << 24)


PX4_MODE_STABILIZE = _px4_mode(7, 0)
PX4_MODE_ALTHOLD = _px4_mode(2, 0)
PX4_MODE_GPS = _px4_mode(3, 0)
PX4_MODE_MISSION = _px4_mode(4, 4)
PX4_MODE_RTL = _px4_mode(4, 5)
PX4_PARAM_CP_DIST = "CP_DIST"
PX4_CP_DIST_OFF = -1.0
PX4_CP_DIST_ON = 5.0

DEM_MAGIC = b"TDEM1\x00"
DEM_HDR = struct.Struct("<6s4i4d")

DEFAULT_CONFIG = {
    "link_mode": "shared",
    "connect_mode": "always",
    "qgc_timeout_s": 10.0,
    "sysid": 1,
    "debug": False,
    "qgc_host": "127.0.0.1",
    "qgc_port": 14550,
    "local_port": 14555,
    "rx_diagnostics": False,
    "qgc_output": {
        "enabled": False,
        "exclude": ["DEBUG", "DEBUG_VECT", "DEBUG_FLOAT_ARRAY", "NAMED_VALUE_FLOAT", "NAMED_VALUE_INT"],
        "max_hz": {
            "GIMBAL_MANAGER_STATUS": 5,
            "GIMBAL_DEVICE_ATTITUDE_STATUS": 5,
            "GIMBAL_MANAGER_INFORMATION": 1,
            "RADIO_STATUS": 1,
        },
    },
    "gimbals": [
        {
            "name": "A10T",
            "ip": "192.168.2.211",
            "port": 2000,
            "compid": 154,
            "device_id": 1,
            "candidates": ["192.168.2.211:2000", "192.168.2.212:2000", "192.168.2.213:2000"],
        }
    ],
    "rtsp_port": 554,
    "default_active": 154,
    "reset_zoom_on_start": True,
    "sim_gps_port": 0,
    "gimbal_poll_hz": 5,
    "max_yaw_rate_dps": 15.0,
    "max_pitch_rate_dps": 15.0,
    "status_interval_s": 30.0,
    "wheel_gimbal": {
        "enabled": True,
        "device_index": 0,
        "device_name_match": "HZY",
        "yaw_axis": 5,
        "pitch_axis": 4,
        "invert_yaw": False,
        "invert_pitch": False,
        "deadzone": 0.08,
        "poll_hz": 20,
        "zoom_out_button": 0,
        "zoom_in_button": 3,
        "center_button": 1,
        "eo_ir_button": 2,
        "mode_rtl_button": 8,
        "mode_gps_button": 4,
        "mode_althold_button": 6,
        "mode_stabilize_button": 7,
        "mode_mission_button": 5,
        "collision_avoid_button": 9,
        "collision_avoid_axis": None,
        "collision_avoid_axis_threshold": 0.8,
        "collision_avoid_hold_s": 0.3,
    },
    "rc_camera_input": {
        "enabled": True,
        "device_name_match": "TX15,TX12",
        "poll_hz": 20,
        "pitch_axis": 6,
        "pitch_rate_dps": 15.0,
        "invert_pitch": False,
        "pitch_deadzone": 0.08,
        "yaw_rate_dps": 15.0,
        "invert_yaw": False,
        "yaw_mode_axis": None,
        "yaw_mode_button": None,
        "yaw_mode_axis_threshold": 0.5,
        "invert_yaw_mode": False,
        "zoom_axis": 5,
        "invert_zoom": False,
        "zoom_deadzone": 0.08,
        "eo_ir_axis": 8,
        "eo_ir_axis_threshold": 0.5,
        "invert_eo_ir": True,
        "tilt90_axis": 7,
        "tilt90_axis_threshold": 0.5,
        "invert_tilt90": False,
        "center_axis": 2,
        "center_axis_threshold": 0.5,
        "invert_center": False,
        "device_profiles": {
            "TX15": {
                "pitch_axis": 6,
                "zoom_axis": 5,
                "eo_ir_axis": 8,
                "invert_eo_ir": True,
                "tilt90_axis": 7,
                "center_axis": 2,
            },
            "TX12": {
                "axes": 8,
                "pitch_axis": 5,
                "zoom_axis": 4,
                "eo_ir_axis": None,
                "eo_ir_button": 0,
                "tilt90_axis": 7,
                "center_axis": 6,
                "pitch_deadzone": 0.3,
                "zoom_deadzone": 0.3,
                "yaw_mode_button": 1,
                "invert_yaw_mode": True,
                "invert_yaw": True,
            },
        },
    },
    "fc_mode_link": {
        "enabled": True,
        "candidates": ["192.168.50.35:1472", "192.168.50.35:1473", "192.168.50.35:1474"],
        "probe_interval_s": 2.0,
        "silence_timeout_s": 6.0,
        "heartbeat_interval_s": 0.25,
    },
    "finite_move": {"enabled": True, "seconds": 1.0},
    "angle_hold": {"enabled": False, "deadband_deg": 0.3, "max_rate_dps": 0.6},
    "camera_osd": {
        "enabled": True,
        "mgrs": True,
        "gps_feed_hz": 5.0,
        "height_ref": "home",
        "zero_on_ground": False,
        "send_velocity": False,
        "send_attitude": True,
        "query_timeout_s": 2.0,
        "fallback_osd1": 0,
        "fallback_osd2": 8,
        "osd2_param2": 0,
    },
    "signal_link": {
        "enabled": True,
        "hosts": ["192.168.2.171", "192.168.2.172"],
        "username": "admin",
        "password": "",
        "poll_interval_s": 2.0,
        "ssh_enabled": True,
        "ssh_port": 22,
        "ssh_iface": "ath0",
        "ssh_hostkeys": {},
        "http_fallback": True,
        "scan_freqs": [5180, 5200, 5220, 5240, 5500, 5520, 5540, 5560, 5745, 5765, 5785, 5805],
        "port_ssids": {"1472": "GIS_TOP_DRONE1", "1473": "GIS_TOP_DRONE2", "1474": "GIS_TOP_DRONE3"},
    },
}

# --- Optional dependencies ----------------------------------------------------
MAV_IMPORT_ERROR = None
try:
    from pymavlink.dialects.v20 import common as mav
except Exception as _e:
    mav = None
    MAV_IMPORT_ERROR = f"{type(_e).__name__}: {_e}"

PYGAME_IMPORT_ERROR = None
try:
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import pygame
except Exception as _e:
    pygame = None
    PYGAME_IMPORT_ERROR = f"{type(_e).__name__}: {_e}"

try:
    import paramiko
except Exception:
    paramiko = None

if mav is not None:
    GIMBAL_CAP = (
        mav.GIMBAL_MANAGER_CAP_FLAGS_HAS_NEUTRAL
        | mav.GIMBAL_MANAGER_CAP_FLAGS_HAS_PITCH_AXIS
        | mav.GIMBAL_MANAGER_CAP_FLAGS_HAS_PITCH_FOLLOW
        | mav.GIMBAL_MANAGER_CAP_FLAGS_HAS_YAW_AXIS
        | mav.GIMBAL_MANAGER_CAP_FLAGS_HAS_YAW_FOLLOW
    )
    DEVICE_CAP = (
        mav.GIMBAL_DEVICE_CAP_FLAGS_HAS_NEUTRAL
        | mav.GIMBAL_DEVICE_CAP_FLAGS_HAS_PITCH_AXIS
        | mav.GIMBAL_DEVICE_CAP_FLAGS_HAS_PITCH_FOLLOW
        | mav.GIMBAL_DEVICE_CAP_FLAGS_HAS_YAW_AXIS
        | mav.GIMBAL_DEVICE_CAP_FLAGS_HAS_YAW_FOLLOW
    )
    CAMERA_CAP_TRACKING = (
        mav.CAMERA_CAP_FLAGS_HAS_TRACKING_POINT
        | mav.CAMERA_CAP_FLAGS_HAS_TRACKING_RECTANGLE
        | mav.CAMERA_CAP_FLAGS_HAS_BASIC_ZOOM
        | mav.CAMERA_CAP_FLAGS_HAS_VIDEO_STREAM
    )
else:
    GIMBAL_CAP = 0
    DEVICE_CAP = 0
    CAMERA_CAP_TRACKING = 0

LOG = logging.getLogger("bridge")
_STOP_EVENT = threading.Event()


def set_title(text: str) -> None:
    if sys.stdout.isatty():
        sys.stdout.write(f"\033]0;{text}\007")
        sys.stdout.flush()


def install_signal_handlers() -> None:
    def _handle(signum, _frame):
        name = signal.Signals(signum).name if signum in signal.Signals._value2member_map_ else str(signum)
        LOG.info("종료 신호 수신: %s", name)
        _STOP_EVENT.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle)
        except Exception:
            pass


def setup_log(debug: bool) -> None:
    LOG.setLevel(logging.DEBUG if debug else logging.INFO)
    LOG.handlers.clear()
    fmt = logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-5s %(message)s", datefmt="%H:%M:%S")
    fh = RotatingFileHandler(LOG_PATH, maxBytes=3_000_000, backupCount=2, encoding="utf-8")
    fh.setFormatter(fmt)
    LOG.addHandler(fh)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    LOG.addHandler(sh)


def log_banner(argv: list[str]) -> None:
    LOG.info("")
    LOG.info("#" * 72)
    LOG.info("# 실행 시각 : %s", time.strftime("%Y-%m-%d %H:%M:%S"))
    LOG.info("# 플랫폼    : macOS / %s (Python %s)", sys.platform, sys.version.split()[0])
    LOG.info("# 버전      : %s", VERSION)
    LOG.info("# 인자      : %s", " ".join(argv) if argv else "(없음)")
    LOG.info("# 실행 파일 : %s", os.path.abspath(sys.argv[0]))
    LOG.info("# 작업 폴더 : %s", os.getcwd())
    LOG.info("# 설정 파일 : %s", CONFIG_PATH)
    LOG.info("# 로그 파일 : %s", LOG_PATH)
    LOG.info("# 지형 폴더 : %s", DEM_DIR)
    LOG.info("# pymavlink : %s", "정상" if mav else f"없음 ({MAV_IMPORT_ERROR})")
    LOG.info("# pygame    : %s", "정상" if pygame else f"없음 ({PYGAME_IMPORT_ERROR})")
    LOG.info("# paramiko  : %s", "정상" if paramiko else "없음 (/usr/bin/ssh 폴백)")
    LOG.info("#" * 72)


def hx(b: bytes) -> str:
    return " ".join(f"{x:02X}" for x in b)


def _resolve_ip(host: str) -> str:
    try:
        return socket.gethostbyname(host)
    except OSError:
        return host


def _deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> tuple[dict, str | None, bool]:
    created = False
    if not os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
                json.dump(DEFAULT_CONFIG, fh, indent=2, ensure_ascii=False)
            created = True
        except OSError as e:
            return _deep_merge(DEFAULT_CONFIG, {}), f"config.json 생성 실패: {e}", False
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            return _deep_merge(DEFAULT_CONFIG, {}), "config.json 최상위가 객체가 아닙니다", created
        return _deep_merge(DEFAULT_CONFIG, raw), None, created
    except Exception as e:
        return _deep_merge(DEFAULT_CONFIG, {}), f"config.json 파싱 실패: {e}", created


# --- Viewpro framing ----------------------------------------------------------
def vl_frame(frame_id: int, data: bytes) -> bytes:
    n = len(data) + 3
    if not (4 <= n <= 63):
        raise ValueError(f"body length 범위 초과: {n}")
    buf = bytearray([0x55, 0xAA, 0xDC, n, frame_id])
    buf += data
    cs = buf[3]
    for i in range(n - 2):
        cs ^= buf[4 + i]
    buf.append(cs & 0xFF)
    return bytes(buf)


def tcp_wrap(frame: bytes) -> bytes:
    return bytes([0xEB, 0x90, len(frame)]) + frame + bytes([sum(frame) & 0xFF])


def vl_checksum_ok(frame: bytes) -> bool:
    if len(frame) < 6:
        return False
    n = frame[3] & 0x3F
    if len(frame) != n + 3:
        return False
    cs = frame[3]
    for i in range(n - 2):
        cs ^= frame[4 + i]
    return (cs & 0xFF) == frame[-1]


def c1_word(cmd: int, speed: int = 0, sensor: int = 0, laser: int = 0) -> int:
    return ((laser & 7) << 13) | ((cmd & 127) << 6) | ((speed & 7) << 3) | (sensor & 7)


def u_frame(cmd: int, params: bytes = b"") -> bytes:
    return vl_frame(FID_U, bytes([cmd]) + bytes(params).ljust(9, b"\x00")[:9])


def _wrap180(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


def _ang16(deg: float) -> int:
    v = int(round(_wrap180(deg) * 65536.0 / 360.0))
    return max(-32768, min(32767, v))


def _i16(v: float) -> int:
    return max(-32768, min(32767, int(round(v))))


def m_ahrs_frame(
    lat_e7: int,
    lon_e7: int,
    alt_mm: int,
    rel_alt_mm: int,
    roll_deg: float,
    pitch_deg: float,
    yaw_deg: float,
    vn_cms: int = 0,
    ve_cms: int = 0,
    vd_cms: int = 0,
    vdop_cent: int = 100,
    pos_mark: int = 1,
    utc_ts: float | None = None,
    attitude: bool = True,
    attitude_zero: bool = False,
) -> bytes:
    if utc_ts is None:
        utc_ts = time.time()
    tm = time.gmtime(utc_ts)
    date = ((tm.tm_mday & 31) << 11) | ((tm.tm_mon & 15) << 7) | ((tm.tm_year - 2000) & 127)
    tod = int((utc_ts % 86400.0) * 100) & 0xFFFFFF
    data = bytearray([3 if attitude else 2, 0, 0, 0])
    data += struct.pack(">i", int(rel_alt_mm))
    if attitude:
        if attitude_zero:
            data += b"\x00\x00\x00\x00\x00\x00"
        else:
            data += struct.pack(">hhh", _ang16(roll_deg), _ang16(pitch_deg), _ang16(yaw_deg))
    data += struct.pack(">H", date) + tod.to_bytes(3, "big")
    data += struct.pack(">h", _i16(yaw_deg * 100.0))
    data += struct.pack(">iii", int(lat_e7), int(lon_e7), int(alt_mm))
    data += struct.pack(">hhHh", _i16(vn_cms), _i16(ve_cms), max(0, min(65535, int(vdop_cent))), _i16(vd_cms))
    target = 42 if attitude else 36
    if len(data) < target:
        data += bytes(target - len(data))
    data = data[:target]
    return vl_frame(FID_M_AHRS, bytes(data))


def a1_rate(yaw_dps: float, pitch_dps: float, roll_dps: float = 0.0) -> bytes:
    def q(v: float) -> int:
        return max(-32768, min(32767, int(round(v * 100.0))))

    return struct.pack(">Bhhhh", 0x01, q(yaw_dps), q(pitch_dps), q(roll_dps), 0)


def a1_abs(yaw: float, pitch: float, speed_dps: float = 15.0) -> bytes | None:
    if abs(yaw) > 170.0 or not (-85.0 <= pitch <= 25.0):
        return None

    def q(v: float) -> int:
        return max(-32768, min(32767, int(round(v * 65536.0 / 360.0))))

    return struct.pack(">BhhhH", 0x0B, q(yaw), q(pitch), 0, max(1, int(round(speed_dps * 100))))


def a1_angle(yaw_deg: float, pitch_deg: float, roll_deg: float = 0.0, speed_dps: float = 15.0) -> bytes:
    def q(v: float) -> int:
        return max(-32768, min(32767, int(round(v * 32768.0 / 360.0))))

    spd = max(0, min(65535, int(round(speed_dps * 100.0))))
    return struct.pack(">BhhhH", 0x1B, q(yaw_deg), q(pitch_deg), q(roll_deg), spd)


def a1_abs720(yaw: float, pitch: float, speed_dps: float = 15.0) -> bytes | None:
    if abs(yaw) > 170.0 or not (-43.0 <= pitch <= 123.0):
        return None
    return a1_angle(yaw, pitch, 0.0, max(1.0, speed_dps))


def a1_mode(cmd: int) -> bytes:
    return struct.pack(">Bhhhh", cmd, 0, 0, 0, 0)


def e1_frame(basic_cmd: int, track_source: int = 0, param2: int = 0) -> bytes:
    return vl_frame(FID_E1, bytes([basic_cmd & 0xFF, track_source & 0xFF, param2 & 0xFF]))


def e2_track_frame(ext_cmd: int, x: int, y: int) -> bytes:
    data = bytes(2) + bytes(3) + bytes([ext_cmd & 0xFF]) + struct.pack(">hh", int(x), int(y))
    return vl_frame(FID_E2_COMBO, data)


def c2_frame(cmd: int, param: int = 0) -> bytes:
    data = bytes(2) + bytes([cmd & 0xFF]) + struct.pack(">H", param & 0xFFFF) + bytes(5)
    return vl_frame(FID_E2_COMBO, data)


def zoom_axis_frame(v: float) -> bytes:
    v = max(-1.0, min(1.0, float(v)))
    at_center = abs(v) < 0.02
    byte9 = 0 if at_center else 2
    byte10 = ZOOM_AXIS_CENTER if at_center else max(1, min(127, round(ZOOM_AXIS_CENTER + v * ZOOM_AXIS_AMPLITUDE)))
    data = bytes([0x0F]) + bytes(8) + bytes([byte9, byte10 & 0xFF]) + bytes(3)
    return vl_frame(FID_ZOOM_AXIS, data)


def norm_to_a10t_xy(x_norm: float, y_norm: float) -> tuple[int, int]:
    x = max(-960, min(960, round((x_norm - 0.5) * 1920)))
    y = max(-540, min(540, round((y_norm - 0.5) * 1080)))
    return x, y


HEARTBEAT_FRAME = vl_frame(FID_HB, b"\x00")
RECENTER_FRAME = vl_frame(FID_A1, a1_mode(PITCH_MODE_HOME))


def _gimbal_candidates(g: dict) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for item in g.get("candidates", []) or []:
        if isinstance(item, str) and ":" in item:
            h, _, p = item.rpartition(":")
            try:
                out.append((h.strip(), int(p.strip())))
            except ValueError:
                pass
    ip = g.get("ip", "192.168.2.211")
    port = int(g.get("port", 2000))
    if (ip, port) not in out:
        out.insert(0, (ip, port))
    return out


def resolve_gimbals(cfg: dict) -> list[dict]:
    out = []
    for idx, g in enumerate(cfg.get("gimbals", [])):
        gg = dict(g)
        gg.setdefault("name", f"Gimbal{idx + 1}")
        gg.setdefault("ip", "192.168.2.211")
        gg.setdefault("port", 2000)
        gg.setdefault("compid", 154 + idx)
        gg.setdefault("device_id", idx + 1)
        gg["candidates"] = _gimbal_candidates(gg)
        out.append(gg)
    return out


def euler_to_quat(r: float, p: float, y: float) -> list[float]:
    cr, sr = math.cos(r * 0.5), math.sin(r * 0.5)
    cp, sp = math.cos(p * 0.5), math.sin(p * 0.5)
    cy, sy = math.cos(y * 0.5), math.sin(y * 0.5)
    return [
        cr * cp * cy + sr * sp * sy,
        sr * cp * cy - cr * sp * sy,
        cr * sp * cy + sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
    ]


def _uint8_32(s: str) -> bytes:
    return s.encode("ascii", "ignore")[:32].ljust(32, b"\x00")


def _apply_deadzone(v: float, deadzone: float) -> float:
    av = abs(v)
    if av < deadzone:
        return 0.0
    sign = 1.0 if v >= 0.0 else -1.0
    return sign * min(1.0, (av - deadzone) / max(1e-6, 1.0 - deadzone))


# --- Terrain (DEM .tdm + QGC fallback) ----------------------------------------
class DemTiles:
    def __init__(self, folder: str):
        self.folder = folder
        self.bbox: tuple[float, float, float, float] | None = None
        self._tiles: dict[tuple[int, int], tuple | None] = {}
        self._rows: dict[tuple[int, int, int], list[float]] = {}
        idx_path = os.path.join(folder, "index.json")
        try:
            with open(idx_path, "r", encoding="utf-8") as fh:
                meta = json.load(fh)
            self.bbox = tuple(meta["bbox"])
            LOG.info("지형 파일: %s (타일 %d개, 범위 %s)", folder, len(meta.get("tiles", [])), self.bbox)
        except (OSError, ValueError, KeyError):
            LOG.warning("지형 파일 없음 또는 손상: %s -- 1순위(남한 지형) 사용 불가, QGC 지형으로 대체", folder)

    def _tile(self, la: int, lo: int):
        key = (la, lo)
        if key in self._tiles:
            return self._tiles[key]
        name = f"{'N' if la >= 0 else 'S'}{abs(la):02d}{'E' if lo >= 0 else 'W'}{abs(lo):03d}.tdm"
        path = os.path.join(self.folder, name)
        t = None
        try:
            fh = open(path, "rb")
            hdr = DEM_HDR.unpack(fh.read(DEM_HDR.size))
            if hdr[0] == DEM_MAGIC:
                n_rows = hdr[3]
                offs = struct.unpack(f"<{n_rows + 1}I", fh.read(4 * (n_rows + 1)))
                t = (hdr, offs, fh)
            else:
                fh.close()
        except OSError:
            t = None
        self._tiles[key] = t
        return t

    def _row(self, la: int, lo: int, t, r: int) -> list[float]:
        key = (la, lo, r)
        v = self._rows.get(key)
        if v is not None:
            return v
        hdr, offs, fh = t
        fh.seek(offs[r])
        raw = zlib.decompress(fh.read(offs[r + 1] - offs[r]))
        d = struct.unpack(f"<{hdr[4]}h", raw)
        acc = 0
        vals: list[float] = []
        for x in d:
            acc += x
            vals.append(float(acc))
        if len(self._rows) > 16:
            self._rows.clear()
        self._rows[key] = vals
        return vals

    def elevation(self, lat: float, lon: float) -> float | None:
        la = math.floor(lat)
        lo = math.floor(lon)
        t = self._tile(la, lo)
        if t is None:
            b = self.bbox
            if b and b[0] <= lat < b[1] and b[2] <= lon < b[3]:
                return 0.0
            return None
        hdr, _, _ = t
        # hdr = (magic, lat_floor, lon_floor, rows, cols, lat_top, lon_left, dlat, dlon)
        rows, cols, lat_top, lon_left, dlat, dlon = hdr[3], hdr[4], hdr[5], hdr[6], hdr[7], hdr[8]
        rf = max(0.0, min(rows - 1.0001, (lat_top - lat) / dlat))
        cf = max(0.0, min(cols - 1.0001, (lon - lon_left) / dlon))
        r0, c0 = int(rf), int(cf)
        dr, dc = rf - r0, cf - c0
        row0 = self._row(la, lo, t, r0)
        row1 = self._row(la, lo, t, min(rows - 1, r0 + 1))
        c1 = min(cols - 1, c0 + 1)
        v00, v01 = row0[c0], row0[c1]
        v10, v11 = row1[c0], row1[c1]
        return (v00 * (1 - dc) + v01 * dc) * (1 - dr) + (v10 * (1 - dc) + v11 * dc) * dr

    def close(self) -> None:
        for t in self._tiles.values():
            if t is not None:
                try:
                    t[2].close()
                except OSError:
                    pass
        self._tiles.clear()


class QgcTerrain:
    SPACING = 30
    ROWS = 7
    COLS = 8
    MAX_AGE = 120.0

    def __init__(self):
        self.send = None
        self.cur = None
        self.prev = None
        self.t_req = 0.0
        self.n_rx = 0

    def on_terrain_data(self, m) -> None:
        if not self.cur:
            return
        req = self.cur["req"]
        if (m.lat, m.lon, m.grid_spacing) != (req[0], req[1], req[2]):
            return
        pts = self.cur.setdefault("pts", {})
        now = time.time()
        for i in range(4):
            for j in range(4):
                pass
        r0, c0 = divmod(m.gridbit, 4)
        for idx, elev in enumerate(m.data):
            rr = r0 * 4 + idx // 4
            cc = c0 * 4 + idx % 4
            pts[(rr, cc)] = (float(elev), now)
        self.n_rx += 1

    def elevation(self, now: float, lat: float, lon: float) -> float | None:
        for g in (self.cur, self.prev):
            if not g or "pts" not in g:
                continue
            req = g["req"]
            lat0, lon0, sp = req[0] / 1e7, req[1] / 1e7, req[2]
            dy = (lat - lat0) * 111320.0 / sp
            dx = (lon - lon0) * 111320.0 * math.cos(math.radians(lat0)) / sp
            rr, cc = int(round(dy)), int(round(dx))
            pt = g["pts"].get((rr, cc))
            if pt and now - pt[1] <= self.MAX_AGE:
                return pt[0]
        return None


class TerrainProvider:
    def __init__(self, dem_dir: str):
        self.dem = DemTiles(dem_dir)
        self.qgc = QgcTerrain()

    def terrain_msl(self, now: float, lat: float, lon: float) -> float | None:
        h = self.dem.elevation(lat, lon)
        if h is not None:
            return h
        return self.qgc.elevation(now, lat, lon)


# --- SimGps (optional test injector) -----------------------------------------
class SimGps:
    TYPES = ("GPS_RAW_INT", "GLOBAL_POSITION_INT", "ALTITUDE", "ATTITUDE")
    COMPID = 220
    MAX_AGE = 5.0

    def __init__(self, port: int):
        self.sock = None
        self.parser = None
        self.nav: dict[str, tuple[object, float]] = {}
        self.on = False
        if port and port > 0 and mav is not None:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.bind(("127.0.0.1", int(port)))
                s.setblocking(False)
                self.sock = s
                self.parser = mav.MAVLink(None)
                self.parser.robust_parsing = True
            except OSError:
                s.close()

    def poll(self, now: float) -> None:
        if not self.sock or not self.parser:
            return
        for _ in range(500):
            try:
                data, _ = self.sock.recvfrom(4096)
            except OSError:
                break
            msgs = self.parser.parse_buffer(data) or []
            for m in msgs:
                if m.get_type() in self.TYPES and m.get_srcComponent() == self.COMPID:
                    self.nav[m.get_type()] = (m, now)

    def active(self, now: float, fc) -> bool:
        g = self.nav.get("GLOBAL_POSITION_INT") or self.nav.get("GPS_RAW_INT")
        ok = bool(g and now - g[1] <= self.MAX_AGE)
        if fc and fc.fc_addr and (fc.fc_base_mode & (mav.MAV_MODE_FLAG_SAFETY_ARMED if mav else 128)):
            ok = False
        if ok != self.on:
            self.on = ok
            LOG.warning("모의 GPS: %s", "가짜 위치 표시 시작 (시험용)" if ok else "가짜 위치 표시 중지")
        return ok


# --- GimbalLink (Viewpro A10T TCP) -------------------------------------------
class GimbalLink:
    def __init__(
        self,
        compid: int,
        ip: str,
        port: int,
        name: str,
        poll_hz: float,
        debug: bool,
        candidates: list[tuple[str, int]] | None = None,
    ):
        self.compid = compid
        self.ip = ip
        self.port = port
        self.name = name
        self.poll_hz = max(1.0, float(poll_hz))
        self.debug = debug
        self.candidates = list(candidates) if candidates else [(ip, port)]
        self.active_candidate: tuple[str, int] | None = None

        self.sock: socket.socket | None = None
        self.connected = False
        self.enabled = True
        self.fc_paired = True
        self.last_rx = 0.0
        self.last_status = 0.0
        self.last_error = ""
        self.tx_count = 0
        self.rx_frames = 0
        self.rx_bytes = 0
        self.checksum_errors = 0

        self.roll = 0.0
        self.pitch = 0.0
        self.yaw = 0.0
        self.primary_sysid = 0
        self.primary_compid = 0
        self.zoom_ratio = 1.0
        self.eo_dzoom_ratio = 1.0
        self._zoom_lock = threading.Lock()
        self._zoom_dir = 0
        self._zoom_t_last = 0.0
        self._zoom_stop_timer: threading.Timer | None = None
        self._zoom_target_pct = 0.0
        self._eo_dzoom_dir = 0
        self._eo_dzoom_t_last = 0.0
        self._eo_zoom_mode = False
        self._eo_dzoom_on_sent = False
        self._reported_zoom: tuple[float, float] | None = None
        self._osd_state = "idle"
        self._osd_t = 0.0
        self._osd_cfg: dict = {}
        self._reset_zoom_on_start = False

        self._tx_lock = threading.Lock()
        self._buf = bytearray()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._goto: tuple[float, float, float] | None = None
        self._finite_until = 0.0
        self._finite_stop_sent = True

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"Gimbal-{self.name}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._close()

    def join(self, timeout: float = 2.0) -> None:
        if self._thread:
            self._thread.join(timeout=timeout)

    def set_active_candidate(self, cand: tuple[str, int] | None) -> None:
        self.active_candidate = cand
        if cand is not None and not self.connected:
            self.ip, self.port = cand

    def _close(self) -> None:
        s = self.sock
        self.sock = None
        self.connected = False
        if s is not None:
            try:
                s.close()
            except OSError:
                pass

    def _connect_any(self) -> bool:
        cands = [self.active_candidate] if self.active_candidate else self.candidates
        for ip, port in cands:
            if self._stop.is_set():
                return False
            t0 = time.monotonic()
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(2.0)
            try:
                s.connect((ip, port))
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                s.settimeout(0.25)
                self.sock = s
                self.ip, self.port = ip, port
                self.connected = True
                self.last_error = ""
                ms = int((time.monotonic() - t0) * 1000)
                LOG.info("[%s] TCP 연결 성공  %s:%d  (%d ms)", self.name, ip, port, ms)
                self._osd_begin()
                if self._reset_zoom_on_start:
                    self._zoom_reset_begin()
                return True
            except OSError as e:
                s.close()
                self.last_error = f"{ip}:{port} {e}"
        return False

    def _run(self) -> None:
        hb_interval = 1.0 / self.poll_hz
        last_hb = 0.0
        while not self._stop.is_set():
            if not self.enabled or not self.fc_paired:
                if self.connected:
                    self._close()
                self.last_error = "매칭된 FC 없음 -- 카메라 연결 보류"
                time.sleep(0.3)
                continue
            if not self.connected:
                if not self._connect_any():
                    time.sleep(1.5)
                    continue
                last_hb = 0.0
            now = time.monotonic()
            if now - last_hb >= hb_interval:
                self.send_frame(HEARTBEAT_FRAME, "HB")
                last_hb = now
            self._osd_service(now)
            self._finite_service(now)
            self._service_goto()
            try:
                chunk = self.sock.recv(2048) if self.sock else b""
                if not chunk:
                    LOG.warning("[%s] TCP 연결 종료됨 (%s:%d)", self.name, self.ip, self.port)
                    self._close()
                    continue
                self.rx_bytes += len(chunk)
                self.last_rx = time.time()
                self._buf.extend(chunk)
                self._parse()
            except socket.timeout:
                continue
            except OSError as e:
                self.last_error = str(e)
                LOG.warning("[%s] TCP 수신 오류: %s", self.name, e)
                self._close()

    def send_frame(self, frame: bytes, label: str = "") -> bool:
        with self._tx_lock:
            s = self.sock
            if s is None or not self.connected:
                return False
            try:
                s.sendall(tcp_wrap(frame))
                self.tx_count += 1
                if self.debug and label != "HB":
                    LOG.debug("[%s] TX %s: %s", self.name, label, hx(frame))
                return True
            except OSError as e:
                self.last_error = str(e)
                return False

    def send_a1(self, data: bytes, label: str = "", seconds: float = 0.0) -> bool:
        ok = self.send_frame(vl_frame(FID_A1, data), label)
        if ok and seconds > 0:
            self._finite_until = time.monotonic() + seconds
            self._finite_stop_sent = False
        return ok

    def _finite_service(self, now: float) -> None:
        if not self._finite_stop_sent and now >= self._finite_until:
            self._finite_stop_sent = True
            self.send_frame(vl_frame(FID_A1, a1_rate(0.0, 0.0, 0.0)), "STOP")

    def send_motion_stop(self, label: str = "STOP", cancel_goto: bool = True) -> None:
        if cancel_goto:
            self._goto = None
        self._finite_stop_sent = True
        self.send_frame(vl_frame(FID_A1, a1_rate(0.0, 0.0, 0.0)), label)

    def goto_angle(self, yaw_deg: float, pitch_deg: float) -> None:
        self._goto = (yaw_deg, pitch_deg, time.monotonic())
        pkt = a1_abs720(yaw_deg, pitch_deg, 25.0)
        if pkt is not None:
            self.send_a1(pkt, f"GOTO({yaw_deg:.1f},{pitch_deg:.1f})")

    def cancel_goto(self) -> None:
        self._goto = None

    def _service_goto(self) -> None:
        if not self._goto:
            return
        ty, tp, t0 = self._goto
        if time.monotonic() - t0 > GOTO_TIMEOUT_S:
            self._goto = None
            return
        if abs(_wrap180(ty - self.yaw)) <= GOTO_TOLERANCE_DEG and abs(tp - self.pitch) <= GOTO_TOLERANCE_DEG:
            self._goto = None

    def _advance_zoom_locked(self) -> None:
        now = time.monotonic()
        if self._zoom_dir != 0 and self._zoom_t_last > 0:
            dt = now - self._zoom_t_last
            rate = (ZOOM_MAX_RATIO - 1.0) / ZOOM_RAMP_TIME_S
            self.zoom_ratio = max(1.0, min(ZOOM_MAX_RATIO, self.zoom_ratio + self._zoom_dir * rate * dt))
        self._zoom_t_last = now

    def set_zoom(self, direction: int) -> None:
        with self._zoom_lock:
            if self._zoom_stop_timer is not None:
                self._zoom_stop_timer.cancel()
                self._zoom_stop_timer = None
            self._advance_zoom_locked()
            self._zoom_dir = direction
        cmd = CMD_ZOOM_IN if direction > 0 else (CMD_ZOOM_OUT if direction < 0 else CMD_STOP_ZOOM_FOCUS)
        spd = 4 if direction != 0 else 0
        self.send_c1(c1_word(cmd, speed=spd), f"ZOOM({direction})")

    def set_zoom_timed(self, direction: int, duration_s: float) -> None:
        with self._zoom_lock:
            if self._zoom_stop_timer is not None:
                self._zoom_stop_timer.cancel()
                self._zoom_stop_timer = None
            self._advance_zoom_locked()
            self._zoom_dir = direction
        cmd = CMD_ZOOM_IN if direction > 0 else (CMD_ZOOM_OUT if direction < 0 else CMD_STOP_ZOOM_FOCUS)
        spd = 4 if direction != 0 else 0
        self.send_c1(c1_word(cmd, speed=spd), f"ZOOM_TIMED({direction},{duration_s:.2f}s)")
        if direction != 0 and duration_s > 0.0:
            def _auto_stop() -> None:
                with self._zoom_lock:
                    self._zoom_stop_timer = None
                    self._advance_zoom_locked()
                    self._zoom_dir = 0
                self.send_c1(c1_word(CMD_STOP_ZOOM_FOCUS, speed=0), "ZOOM_AUTO_STOP")
            t = threading.Timer(duration_s, _auto_stop)
            t.daemon = True
            with self._zoom_lock:
                self._zoom_stop_timer = t
            t.start()

    def reported_zoom_pct(self) -> float:
        rz = self._reported_zoom
        if rz is not None and (time.time() - rz[0]) <= 3.0:
            return max(0.0, min(100.0, (rz[1] - 1.0) / max(0.1, ZOOM_MAX_RATIO - 1.0) * 100.0))
        with self._zoom_lock:
            return max(0.0, min(100.0, (self.zoom_ratio - 1.0) / max(0.1, ZOOM_MAX_RATIO - 1.0) * 100.0))

    def set_zoom_range(self, level_pct: float) -> None:
        lvl = max(0.0, min(100.0, float(level_pct)))
        prev = self.reported_zoom_pct()
        with self._zoom_lock:
            self._zoom_target_pct = lvl
        if lvl <= 2.0:
            dur = max(2.0, (prev / 100.0) * ZOOM_RAMP_TIME_S + 0.8)
            self.set_zoom_timed(-1, dur)
        elif lvl >= 98.0:
            dur = max(2.0, ((100.0 - prev) / 100.0) * ZOOM_RAMP_TIME_S + 0.8)
            self.set_zoom_timed(1, dur)
        else:
            delta = lvl - prev
            if abs(delta) >= 2.0:
                direction = 1 if delta > 0 else -1
                dur = max(0.15, (abs(delta) / 100.0) * ZOOM_RAMP_TIME_S)
                self.set_zoom_timed(direction, dur)
            else:
                self.set_zoom(0)

    def get_total_zoom_ratio(self) -> float:
        with self._zoom_lock:
            self._advance_zoom_locked()
            return self.zoom_ratio * self.eo_dzoom_ratio

    def _zoom_reset_begin(self) -> None:
        self.send_c1(c1_word(CMD_ZOOM_OUT, speed=4), "ZOOM_RESET")
        threading.Timer(ZOOM_RESET_MIN_S, lambda: self.send_c1(c1_word(CMD_STOP_ZOOM_FOCUS, speed=0), "ZOOM_RESET_STOP")).start()
        LOG.info("[%s] 시작 줌 초기화 요청 전송", self.name)

    def send_c1(self, word: int, label: str = "C1") -> bool:
        return self.send_frame(vl_frame(FID_C1, struct.pack(">H", word & 0xFFFF)), label)

    def send_sensor_select(self, sensor: int, label: str = "SENSOR") -> bool:
        return self.send_c1(c1_word(0, 0, sensor), label)

    def send_track_point(self, x_norm: float, y_norm: float, label: str = "TRACK_PT") -> bool:
        x, y = norm_to_a10t_xy(x_norm, y_norm)
        self.send_frame(vl_frame(FID_E1, bytes([E1_CMD_START_TRACK, 0, 0])), label)
        return self.send_frame(e2_track_frame(E2_TRACK_POINT, x, y), label)

    def send_track_rect(self, x1: float, y1: float, x2: float, y2: float, label: str = "TRACK_RECT") -> bool:
        px1, py1 = norm_to_a10t_xy(x1, y1)
        px2, py2 = norm_to_a10t_xy(x2, y2)
        self.send_frame(e2_track_frame(E2_RECT_TOPLEFT, px1, py1), label)
        return self.send_frame(e2_track_frame(E2_RECT_BOTTOMRIGHT, px2, py2), label)

    def send_stop_track(self, label: str = "TRACK_STOP") -> bool:
        return self.send_frame(e1_frame(E1_CMD_STOP_TRACK), label)

    def _osd_begin(self) -> None:
        if not self._osd_cfg.get("enabled", True):
            self._osd_state = "done"
            return
        self._osd_state = "querying"
        self._osd_t = time.monotonic()
        self.send_frame(u_frame(U_QUERY_OSD), "OSD_QUERY")

    def _osd_service(self, now: float) -> None:
        if self._osd_state == "querying" and now - self._osd_t >= float(self._osd_cfg.get("query_timeout_s", 2.0)):
            osd1 = int(self._osd_cfg.get("fallback_osd1", 0))
            osd2 = int(self._osd_cfg.get("fallback_osd2", OSD2_MGRS))
            self._osd_apply(osd1, osd2, from_camera=False)

    def _osd_apply(self, osd1: int, osd2: int, from_camera: bool) -> None:
        new_osd1 = osd1 & ~(OSD1_HIDE_ALL | OSD1_GPS_HIDE)
        new_osd2 = (osd2 | OSD2_MGRS) if self._osd_cfg.get("mgrs", True) else (osd2 & ~OSD2_MGRS)
        p2 = int(self._osd_cfg.get("osd2_param2", 0))
        self.send_frame(u_frame(U_SET_OSD1, bytes([new_osd1])), "OSD1")
        self.send_frame(u_frame(U_SET_OSD2, bytes([new_osd2, p2])), "OSD2")
        self._osd_state = "done"
        LOG.info(
            "[%s] OSD 설정: GPS_1 표시, 좌표=%s (OSD1 0x%02X->0x%02X, OSD2 0x%02X->0x%02X, %s)",
            self.name,
            "MGRS" if self._osd_cfg.get("mgrs", True) else "LL",
            osd1,
            new_osd1,
            osd2,
            new_osd2,
            "카메라 현재값 기준" if from_camera else "폴백 기준",
        )

    def _parse(self) -> None:
        buf = self._buf
        while True:
            idx = buf.find(b"\x55\xAA\xDC")
            if idx < 0:
                if len(buf) > 3:
                    del buf[:-3]
                return
            if idx > 0:
                del buf[:idx]
            if len(buf) < 4:
                return
            n = buf[3] & 0x3F
            total = n + 3
            if n < 4 or total > 66:
                del buf[:1]
                continue
            if len(buf) < total:
                return
            frame = bytes(buf[:total])
            del buf[:total]
            if not vl_checksum_ok(frame):
                self.checksum_errors += 1
                continue
            self.rx_frames += 1
            self._handle(frame)

    def _handle(self, frame: bytes) -> None:
        fid = frame[4]
        data = frame[5:-1]
        if fid == FID_STATUS and len(data) >= 41:
            b1 = data[23:29]
            roll_raw = ((b1[0] & 0x0F) << 8) | b1[1]
            servo_state = (b1[0] >> 4) & 0x0F
            self.roll = roll_raw * 180.0 / 4095.0 - 90.0
            yaw_raw, pitch_raw = struct.unpack(">hh", b1[2:6])
            self.yaw = yaw_raw * 360.0 / 65536.0
            self.pitch = pitch_raw * 360.0 / 65536.0
            self.last_status = time.time()
            reported_zoom_raw = struct.unpack(">H", data[39:41])[0]
            if reported_zoom_raw > 0:
                rz = reported_zoom_raw / 10.0
                self._reported_zoom = (self.last_status, rz)
                if not self._eo_dzoom_on_sent:
                    with self._zoom_lock:
                        self.zoom_ratio = max(1.0, min(ZOOM_MAX_RATIO, rz))
                        self.eo_dzoom_ratio = 1.0
            if self.debug:
                LOG.debug(
                    "[%s] 상태: yaw=%.1f pitch=%.1f roll=%.1f 서보모드=0x%X 광학줌=%.1fx",
                    self.name,
                    self.yaw,
                    self.pitch,
                    self.roll,
                    servo_state,
                    reported_zoom_raw / 10.0,
                )
        elif fid == FID_V and len(data) >= 3 and data[0] == U_QUERY_OSD:
            LOG.info("[%s] OSD 조회 응답: %s", self.name, hx(data))
            if self._osd_state == "querying" and len(data) >= 3:
                self._osd_apply(data[1], data[2], from_camera=True)
        elif self.debug:
            LOG.debug("[%s] 프레임 ID 0x%02X (%s) 데이터 %d바이트", self.name, fid, FRAME_NAMES.get(fid, "미해석"), len(data))

    def stats(self) -> str:
        st = "연결됨" if self.connected else "끊김"
        ago = f"{time.time() - self.last_rx:.1f}s전" if self.last_rx > 0 else "없음"
        err = f"  최근오류={self.last_error}" if self.last_error else ""
        return (
            f" * {self.name}(compid {self.compid}) {st} TX={self.tx_count} "
            f"RX프레임={self.rx_frames} RX바이트={self.rx_bytes} "
            f"체크섬오류={self.checksum_errors} 최근수신={ago}{err}"
        )


# --- FcModeLink ---------------------------------------------------------------
class FcModeLink:
    def __init__(self, cfg: dict):
        self.cfg = cfg or {}
        self.enabled = bool(self.cfg.get("enabled", True))
        self.candidates: list[tuple[str, int]] = []
        for c in self.cfg.get("candidates", []):
            if isinstance(c, str) and ":" in c:
                h, _, p = c.rpartition(":")
                try:
                    self.candidates.append((_resolve_ip(h.strip()), int(p.strip())))
                except ValueError:
                    pass
        self.fixed_candidate_index: int | None = self.cfg.get("fixed_candidate_index")
        self.probe_interval = float(self.cfg.get("probe_interval_s", 2.0))
        self.silence_timeout = float(self.cfg.get("silence_timeout_s", 6.0))
        self.heartbeat_interval = float(self.cfg.get("heartbeat_interval_s", 0.25))
        self.multi = bool(self.cfg.get("multi", False))
        self.sock: socket.socket | None = None
        self.peer_socks: dict[tuple[str, int], socket.socket] = {}
        self.fc_peers: dict[tuple[str, int], dict] = {}
        self._sysid_conflict = False
        self.parser = mav.MAVLink(None) if mav else None
        if self.parser:
            self.parser.robust_parsing = True
        self.encoder = mav.MAVLink(None, srcSystem=255, srcComponent=191) if mav else None
        self.fc_addr: tuple[str, int] | None = None
        self.fc_candidate_index: int | None = None
        self.fc_sysid = 0
        self.fc_base_mode = 0
        self.last_rx = 0.0
        self._t_probe = 0.0
        self._fast_probe_until = 0.0
        self._t_hb = 0.0
        self.n_rx_bytes = 0
        self.n_tx = 0
        self.n_tx_bytes = 0
        self.n_fwd = 0
        self.n_dist_sensor = 0
        self._dist_report_t = time.time()
        self._ds_requested_key: tuple[tuple[str, int], int] | None = None
        self.nav: dict[str, tuple[object, float]] = {}
        self.terrain: TerrainProvider | None = None
        self.sim_gps: SimGps | None = None
        self.height_ref = "home"
        self.camera_send_velocity = False
        self.camera_send_attitude = True
        self.on_state_change = None
        self.on_fc_reply = None

    def start(self) -> None:
        if not self.enabled or not self.candidates or mav is None:
            return
        if self.multi:
            self.peer_socks.clear()
            for addr in self.candidates:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.setblocking(False)
                self.peer_socks[addr] = s
            self.sock = next(iter(self.peer_socks.values()), None)
            LOG.info("FC 모드 링크(동시 연결 모드): 후보 %s", ", ".join(f"{h}:{p}" for h, p in self.candidates))
            return
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setblocking(False)
        self.sock = s
        LOG.info("FC 모드 링크: 후보 %s", ", ".join(f"{h}:{p}" for h, p in self.candidates))

    def stop(self) -> None:
        if self.peer_socks:
            for s in self.peer_socks.values():
                try:
                    s.close()
                except OSError:
                    pass
            self.peer_socks.clear()
            self.sock = None
            return
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def trigger_fast_probe(self, duration_s: float = 8.0) -> None:
        self._t_probe = 0.0
        self._fast_probe_until = max(self._fast_probe_until, time.time() + max(0.0, duration_s))

    def _heartbeat_pkt(self) -> bytes:
        assert self.encoder is not None
        return self.encoder.heartbeat_encode(
            mav.MAV_TYPE_GCS, mav.MAV_AUTOPILOT_INVALID, 0, 0, mav.MAV_STATE_ACTIVE
        ).pack(self.encoder)

    def _sendto(self, pkt: bytes, addr: tuple[str, int]) -> None:
        s = self.peer_socks.get(addr, self.sock) if self.multi else self.sock
        if not s:
            return
        s.sendto(pkt, addr)
        self.n_tx += 1
        self.n_tx_bytes += len(pkt)

    def _request_distance_sensor_10hz(self, addr: tuple[str, int], sysid: int) -> None:
        if not self.encoder or sysid <= 0:
            return
        key = (addr, sysid)
        if self._ds_requested_key == key:
            return
        pkt = self.encoder.command_long_encode(
            sysid,
            mav.MAV_COMP_ID_AUTOPILOT1,
            mav.MAV_CMD_SET_MESSAGE_INTERVAL,
            0,
            float(mav.MAVLINK_MSG_ID_DISTANCE_SENSOR),
            100000.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
        ).pack(self.encoder)
        try:
            self._sendto(pkt, addr)
            self._ds_requested_key = key
            LOG.info("[FC] DISTANCE_SENSOR 10Hz 요청 전송 (%s:%d, sysid=%d)", addr[0], addr[1], sysid)
        except OSError as e:
            LOG.debug("[FC] DISTANCE_SENSOR 10Hz 요청 실패: %s", e)

    def _check_sysid_conflict(self) -> None:
        by_sysid: dict[int, list[int]] = {}
        for (_ip, port), info in self.fc_peers.items():
            sid = int(info.get("sysid", 0))
            if sid > 0:
                by_sysid.setdefault(sid, []).append(port)
        conflicts = [(sid, sorted(ports)) for sid, ports in by_sysid.items() if len(ports) > 1]
        if conflicts:
            sid, ports = conflicts[0]
            if not self._sysid_conflict:
                self._sysid_conflict = True
                port_str = ",".join(str(p) for p in ports)
                LOG.warning("FC SYSID 중복 감지: sysid=%d (포트 %s) -- 각 기체 MAV_SYS_ID를 1/2/3으로 다르게 설정해야 지도에 분리 표시됩니다", sid, port_str)
                print(f"__GD_SYSID_CONFLICT__:{port_str}:sysid={sid}", flush=True)
        elif self._sysid_conflict:
            self._sysid_conflict = False
            print("__GD_SYSID_OK__", flush=True)

    def _poll_multi(self, now: float) -> None:
        for cand_addr, s in list(self.peer_socks.items()):
            for _ in range(100):
                try:
                    data, addr = s.recvfrom(4096)
                except (BlockingIOError, socket.timeout):
                    break
                except OSError:
                    break
                self.n_rx_bytes += len(data)
                if self.on_fc_reply:
                    self.on_fc_reply(data)
                    self.n_fwd += 1
                if not self.parser:
                    continue
                msgs = self.parser.parse_buffer(data) or []
                for m in msgs:
                    mt = m.get_type()
                    if mt == "BAD_DATA":
                        continue
                    self.last_rx = now
                    is_new = cand_addr not in self.fc_peers
                    peer = self.fc_peers.setdefault(
                        cand_addr,
                        {"sysid": 0, "base_mode": 0, "last_rx": now, "last_hb": 0.0, "addr": addr},
                    )
                    peer["last_rx"] = now
                    peer["addr"] = addr
                    sid = m.get_srcSystem()
                    if sid > 0:
                        peer["sysid"] = sid
                    if is_new:
                        LOG.info("FC 동시 연결: %s:%d 연결됨 (sysid=%d, msg=%s)", cand_addr[0], cand_addr[1], peer["sysid"], mt)
                        print(f"__GD_FC_PEER_UP__:{cand_addr[0]}:{cand_addr[1]}:{peer['sysid']}", flush=True)
                        was_disconnected = self.fc_addr is None
                        if self.fc_addr is None:
                            self.fc_addr = cand_addr
                            self.fc_sysid = peer["sysid"]
                            try:
                                self.fc_candidate_index = self.candidates.index(cand_addr)
                            except ValueError:
                                self.fc_candidate_index = None
                            print(f"__GD_FC_LOCKED__:{cand_addr[0]}:{cand_addr[1]}", flush=True)
                        self._check_sysid_conflict()
                        if was_disconnected and self.on_state_change:
                            self.on_state_change(True)
                    elif mt == "HEARTBEAT" and sid > 0 and peer["sysid"] == sid:
                        self._check_sysid_conflict()
                    if cand_addr == self.fc_addr and peer["sysid"] > 0:
                        self._request_distance_sensor_10hz(cand_addr, peer["sysid"])
                    if mt == "HEARTBEAT" and m.get_srcComponent() == mav.MAV_COMP_ID_AUTOPILOT1:
                        peer["base_mode"] = m.base_mode
                        if cand_addr == self.fc_addr:
                            self.fc_base_mode = m.base_mode
                    elif cand_addr == self.fc_addr and mt in ("GLOBAL_POSITION_INT", "GPS_RAW_INT", "ATTITUDE", "ALTITUDE", "HOME_POSITION"):
                        self.nav[mt] = (m, now)
                    elif cand_addr == self.fc_addr and mt == "DISTANCE_SENSOR":
                        self.n_dist_sensor += 1

    def poll(self) -> None:
        if not self.parser:
            return
        now = time.time()
        if self.multi and self.peer_socks:
            self._poll_multi(now)
            return
        if not self.sock:
            return
        for _ in range(200):
            try:
                data, addr = self.sock.recvfrom(4096)
            except (BlockingIOError, socket.timeout):
                break
            except OSError:
                break
            self.n_rx_bytes += len(data)
            if self.on_fc_reply:
                self.on_fc_reply(data)
                self.n_fwd += 1
            msgs = self.parser.parse_buffer(data) or []
            for m in msgs:
                mt = m.get_type()
                if mt == "BAD_DATA":
                    continue
                self.last_rx = now
                if self.fc_addr is None:
                    self.fc_addr = addr
                    self.fc_sysid = m.get_srcSystem()
                    try:
                        self.fc_candidate_index = self.candidates.index(addr)
                    except ValueError:
                        self.fc_candidate_index = None
                    LOG.info(
                        "FC 모드 링크: %s:%d 확정 (sysid=%d, msg=%s, 후보순번=%s)",
                        addr[0],
                        addr[1],
                        self.fc_sysid,
                        mt,
                        self.fc_candidate_index,
                    )
                    print(f"__GD_FC_LOCKED__:{addr[0]}:{addr[1]}", flush=True)
                    if self.on_state_change:
                        self.on_state_change(True)
                if self.fc_addr is not None and self.fc_sysid > 0:
                    self._request_distance_sensor_10hz(self.fc_addr, self.fc_sysid)
                if mt == "HEARTBEAT" and m.get_srcComponent() == mav.MAV_COMP_ID_AUTOPILOT1:
                    self.fc_base_mode = m.base_mode
                elif mt in ("GLOBAL_POSITION_INT", "GPS_RAW_INT", "ATTITUDE", "ALTITUDE", "HOME_POSITION"):
                    self.nav[mt] = (m, now)
                elif mt == "DISTANCE_SENSOR":
                    self.n_dist_sensor += 1

    def service(self, now: float) -> None:
        if self.multi and self.peer_socks:
            # Drop timed-out peers independently
            for cand_addr in list(self.fc_peers.keys()):
                peer = self.fc_peers[cand_addr]
                if now - peer["last_rx"] > self.silence_timeout:
                    LOG.warning("FC 동시 연결: %s:%d 응답 끊김(%.0fs 무응답)", cand_addr[0], cand_addr[1], self.silence_timeout)
                    del self.fc_peers[cand_addr]
                    print(f"__GD_FC_PEER_DOWN__:{cand_addr[0]}:{cand_addr[1]}", flush=True)
                    if self.fc_addr == cand_addr:
                        if self.fc_peers:
                            nxt = next(iter(self.fc_peers.keys()))
                            self.fc_addr = nxt
                            self.fc_sysid = self.fc_peers[nxt]["sysid"]
                            print(f"__GD_FC_LOCKED__:{nxt[0]}:{nxt[1]}", flush=True)
                        else:
                            self.fc_addr = None
                            self.fc_candidate_index = None
                            self.fc_sysid = 0
                            self._ds_requested_key = None
                            print("__GD_FC_LOST__", flush=True)
                            if self.on_state_change:
                                self.on_state_change(False)
                    self._check_sysid_conflict()
            # Keep heartbeats for connected peers & probe unconnected candidates
            pkt = self._heartbeat_pkt()
            probe_iv = min(self.probe_interval, 0.4) if now < self._fast_probe_until else self.probe_interval
            need_probe = (now - self._t_probe >= probe_iv)
            if need_probe:
                self._t_probe = now
            for cand_addr in self.candidates:
                peer = self.fc_peers.get(cand_addr)
                if peer is not None:
                    if now - peer["last_hb"] >= self.heartbeat_interval:
                        peer["last_hb"] = now
                        try:
                            self._sendto(pkt, cand_addr)
                        except OSError:
                            pass
                elif need_probe:
                    try:
                        self._sendto(pkt, cand_addr)
                    except OSError as e:
                        LOG.debug("FC 동시 연결 탐색 실패 %s:%d - %s", cand_addr[0], cand_addr[1], e)
            return
        if not self.sock:
            return
        if self.fc_addr and now - self.last_rx > self.silence_timeout:
            LOG.warning("FC 모드 링크: %s:%d 응답 끊김(%.0fs 무응답) -- 후보 전체 재탐색", self.fc_addr[0], self.fc_addr[1], self.silence_timeout)
            self.fc_addr = None
            self.fc_candidate_index = None
            self.fc_sysid = 0
            self._ds_requested_key = None
            print("__GD_FC_LOST__", flush=True)
            if self.on_state_change:
                self.on_state_change(False)
        if self.fc_addr is None:
            probe_iv = min(self.probe_interval, 0.4) if now < self._fast_probe_until else self.probe_interval
            if now - self._t_probe >= probe_iv:
                self._t_probe = now
                pkt = self._heartbeat_pkt()
                for addr in self.candidates:
                    try:
                        self._sendto(pkt, addr)
                    except OSError as e:
                        LOG.debug("FC 모드 링크: %s:%d 탐색 실패 - %s", addr[0], addr[1], e)
        elif now - self._t_hb >= self.heartbeat_interval:
            self._t_hb = now
            try:
                self._sendto(self._heartbeat_pkt(), self.fc_addr)
            except OSError:
                pass

    def camera_gps_frame(self, now: float, max_age: float = 3.0) -> bytes | None:
        def fresh(name: str):
            item = self.nav.get(name)
            return item[0] if (item and now - item[1] <= max_age) else None

        gpi = fresh("GLOBAL_POSITION_INT")
        gps = fresh("GPS_RAW_INT")
        att = fresh("ATTITUDE")
        altm = fresh("ALTITUDE")
        if gpi is None and gps is None:
            return None
        lat = gpi.lat if gpi else gps.lat
        lon = gpi.lon if gpi else gps.lon
        alt_mm = int(round(altm.altitude_amsl * 1000.0)) if (altm and math.isfinite(altm.altitude_amsl)) else (gpi.alt if gpi else gps.alt)
        rel_mm = gpi.relative_alt if gpi else 0
        if self.height_ref == "agl" and self.terrain:
            t_msl = self.terrain.terrain_msl(now, lat / 1e7, lon / 1e7)
            if t_msl is not None:
                rel_mm = int(round(alt_mm - t_msl * 1000.0))
        roll = math.degrees(att.roll) if att else 0.0
        pitch = math.degrees(att.pitch) if att else 0.0
        yaw = math.degrees(att.yaw) if att else 0.0
        vn = gpi.vx if (gpi and self.camera_send_velocity) else 0
        ve = gpi.vy if (gpi and self.camera_send_velocity) else 0
        vd = gpi.vz if (gpi and self.camera_send_velocity) else 0
        return m_ahrs_frame(lat, lon, alt_mm, rel_mm, roll, pitch, yaw, vn, ve, vd, attitude=self.camera_send_attitude)

    def send_set_mode(self, custom_mode: int, label: str = "SET_MODE") -> bool:
        if not self.sock or not self.fc_addr or not self.encoder:
            LOG.warning("FC 모드 링크: %s -- FC 주소 미확정이라 명령을 보내지 않음", label)
            return False
        base = (self.fc_base_mode | mav.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED) & 0xFF
        pkt = self.encoder.set_mode_encode(self.fc_sysid, base, custom_mode).pack(self.encoder)
        try:
            self._sendto(pkt, self.fc_addr)
            LOG.info("FC 모드 링크: TX %s -> SET_MODE base_mode=0x%02X custom_mode=%d (%s:%d)", label, base, custom_mode, self.fc_addr[0], self.fc_addr[1])
            return True
        except OSError as e:
            LOG.warning("FC 모드 링크: %s 전송 실패 - %s", label, e)
            return False

    def send_param_set(self, param_id: str, value: float, label: str = "PARAM_SET") -> bool:
        if not self.sock or not self.fc_addr or not self.encoder:
            LOG.warning("FC 모드 링크: %s -- FC 주소 미확정이라 명령을 보내지 않음", label)
            return False
        pid = param_id.encode("ascii").ljust(16, b"\x00")[:16]
        pkt = self.encoder.param_set_encode(self.fc_sysid, mav.MAV_COMP_ID_AUTOPILOT1, pid, float(value), mav.MAV_PARAM_TYPE_REAL32).pack(self.encoder)
        try:
            self._sendto(pkt, self.fc_addr)
            LOG.info("FC 모드 링크: TX %s -> PARAM_SET %s=%.3f (%s:%d)", label, param_id, value, self.fc_addr[0], self.fc_addr[1])
            return True
        except OSError as e:
            LOG.warning("FC 모드 링크: %s 전송 실패 - %s", label, e)
            return False

    def forward_from_qgc(self, raw_pkt: bytes, target_sysid: int) -> None:
        if self.multi and self.peer_socks:
            if not self.fc_peers:
                return
            matched = False
            if target_sysid > 0:
                for cand_addr, peer in list(self.fc_peers.items()):
                    if int(peer.get("sysid", 0)) == target_sysid:
                        try:
                            self._sendto(raw_pkt, cand_addr)
                            matched = True
                        except OSError:
                            pass
            if not matched and target_sysid == 0:
                for cand_addr in list(self.fc_peers.keys()):
                    try:
                        self._sendto(raw_pkt, cand_addr)
                    except OSError:
                        pass
        elif self.sock and self.fc_addr:
            try:
                self._sendto(raw_pkt, self.fc_addr)
            except OSError:
                pass


# --- SignalMonitor (macOS SSH via paramiko / ssh + HTTP fallback) -------------
class SignalMonitor:
    _SSH_SIGNAL_CMD = (
        'lua -e \'package.path="/usr/share/lua/?.lua;"..package.path '
        'local ok,t=pcall(require("common.wifi").get_signal_level) '
        'if ok and type(t)=="table" then print(t[1],t[2]) else print("ERR") end\''
    )

    def __init__(self, cfg: dict):
        self.cfg = cfg or {}
        self.enabled = bool(self.cfg.get("enabled", False))
        self.hosts: list[str] = list(self.cfg.get("hosts", []) or [])
        if not self.hosts and self.cfg.get("host"):
            self.hosts = [self.cfg["host"]]
        self.host = self.hosts[0] if self.hosts else ""
        self.username = str(self.cfg.get("username", "admin"))
        self.password = str(self.cfg.get("password", ""))
        self.poll_interval = float(self.cfg.get("poll_interval_s", 2.0))
        self.ssh_enabled = bool(self.cfg.get("ssh_enabled", True))
        self.ssh_port = int(self.cfg.get("ssh_port", 22))
        self.ssh_iface = str(self.cfg.get("ssh_iface", "ath0"))
        self.ssh_hostkeys: dict[str, str] = dict(self.cfg.get("ssh_hostkeys", {}) or {})
        self.http_fallback = bool(self.cfg.get("http_fallback", True))
        self.scan_freqs: list[int] = list(self.cfg.get("scan_freqs", []) or [])
        self.port_ssids: dict[str, str] = {str(k): str(v) for k, v in (self.cfg.get("port_ssids", {}) or {}).items()}
        self._csrf = ""
        self._token_cookie = ""
        self._rssi: int | None = None
        self._freq: int | None = None
        self._consec_both99 = 0
        self._ssh_client = None
        self._ssh_lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def ssid_for_port(self, port: int | str) -> str | None:
        return self.port_ssids.get(str(port))

    @staticmethod
    def _flush_arp(ip: str) -> None:
        if not ip:
            return
        try:
            cmd = ["arp", "-d", ip]
            kwargs: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "timeout": 3}
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            res = subprocess.run(cmd, **kwargs)
            if res.returncode == 0:
                LOG.info("신호링크: ARP 캐시 삭제 완료 (%s)", ip)
            else:
                LOG.info("신호링크: ARP 캐시 삭제 건너뜀 (%s, rc=%d)", ip, res.returncode)
        except Exception as e:
            LOG.info("신호링크: ARP 캐시 삭제 중 예외 (%s) - %s", ip, e)

    @staticmethod
    def _host_only(h: str) -> str:
        return h.split(":", 1)[0].strip()

    def _probe_any_host(self, timeout: float = 0.8) -> str | None:
        for h in self.hosts:
            host = self._host_only(h)
            try:
                with socket.create_connection((host, self.ssh_port if self.ssh_enabled else 80), timeout=timeout):
                    return host
            except OSError:
                continue
        return None

    def resolve_host(self, timeout: float = 0.8) -> str | None:
        found = self._probe_any_host(timeout)
        if found:
            self.host = found
            LOG.info("신호링크: 데이터링크 자동 감지 -> %s (후보: %s)", found, ", ".join(self.hosts))
            return found
        return None

    def _ssh_fingerprint(self, key) -> str:
        digest = hashlib.sha256(key.asbytes()).digest()
        return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")

    def _run_ssh_paramiko(self, host: str, remote_cmd: str, timeout: float = 10.0) -> tuple[int, str, str]:
        assert paramiko is not None
        pinned = self.ssh_hostkeys.get(host)
        client = self._ssh_client
        if client is None:
            client = paramiko.SSHClient()

            class _Pinned(paramiko.MissingHostKeyPolicy):
                def missing_host_key(_self, _cli, _hostname, key):
                    fp = self._ssh_fingerprint(key)
                    if pinned and fp != pinned:
                        raise paramiko.SSHException(f"hostkey mismatch: got {fp}")
                    if not pinned:
                        LOG.info("신호링크: %s SSH 장비 키가 config에 없음 -- 이번 실행만 %s 사용", host, fp)

            client.set_missing_host_key_policy(_Pinned())
            client.connect(
                hostname=host,
                port=self.ssh_port,
                username=self.username,
                password=self.password,
                timeout=timeout,
                banner_timeout=timeout,
                auth_timeout=timeout,
                allow_agent=False,
                look_for_keys=False,
            )
            self._ssh_client = client
        _, stdout, stderr = client.exec_command(remote_cmd, timeout=timeout)
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        rc = stdout.channel.recv_exit_status()
        return rc, out, err

    def _ssh_close(self) -> None:
        with self._ssh_lock:
            if self._ssh_client is not None:
                try:
                    self._ssh_client.close()
                except Exception:
                    pass
                self._ssh_client = None

    def _run_ssh(self, remote_cmd: str, timeout: float = 10.0) -> tuple[int, str, str]:
        if not self.host:
            return -1, "", "no host"
        if paramiko is not None:
            with self._ssh_lock:
                try:
                    return self._run_ssh_paramiko(self.host, remote_cmd, timeout=timeout)
                except Exception as e:
                    self._ssh_close()
                    return -1, "", str(e)
        # Fallback: system /usr/bin/ssh (only when no password auth is needed or sshpass exists)
        ssh_bin = shutil.which("ssh")
        if not ssh_bin:
            return -1, "", "ssh_unavailable"
        cmd = [
            ssh_bin,
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            f"ConnectTimeout={int(max(2, timeout))}",
            "-p",
            str(self.ssh_port),
            f"{self.username}@{self.host}",
            remote_cmd,
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 2)
            return res.returncode, res.stdout, res.stderr
        except Exception as e:
            return -1, "", str(e)

    def _safe_iface(self) -> str:
        return self.ssh_iface if re.fullmatch(r"[A-Za-z0-9_.\-]+", self.ssh_iface) else "ath0"

    def _ensure_ssid_ssh(self, target_ssid: str, arp_host: str = "", wait_s: float = 15.0) -> tuple[bool, str]:
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", target_ssid):
            return False, "invalid_ssid"
        iface = self._safe_iface()
        scan_freq = " ".join(str(int(f)) for f in self.scan_freqs) if self.scan_freqs else ""
        loops = max(4, int(wait_s * 4))
        script = "; ".join(
            [
                f'st=$(wpa_cli -i {iface} status 2>&1) || exit 2',
                'echo "$st"',
                'if echo "$st" | grep -q "^mode=AP"; then exit 3; fi',
                f'echo "$st" | grep -q "^mode=station" || iwconfig {iface} 2>/dev/null | grep -q "Mode:Managed" || exit 3',
                f'if echo "$st" | grep -q "^wpa_state=COMPLETED" && echo "$st" | grep -q "^ssid={target_ssid}$"; then echo "__ALREADY__"; exit 0; fi',
                'old_bssid=""',
                'if echo "$st" | grep -q "^wpa_state=COMPLETED"; then old_bssid=$(echo "$st" | sed -n "s/^bssid=//p"); fi',
                f"wpa_cli -i {iface} disconnect >/dev/null 2>&1",
                f'wpa_cli -i {iface} set_network 0 scan_freq "{scan_freq}" >/dev/null 2>&1' if scan_freq else "true",
                f'[ "$(wpa_cli -i {iface} set_network 0 ssid \'"{target_ssid}"\')" = "OK" ] || exit 4',
                f"wpa_cli -i {iface} enable_network 0 >/dev/null 2>&1",
                f'[ "$(wpa_cli -i {iface} reassociate)" = "OK" ] || exit 5',
                'echo "__CHANGED__"',
                f'i=0; while [ $i -lt {loops} ]; do usleep 250000 2>/dev/null || sleep 1; '
                f'st2=$(wpa_cli -i {iface} status 2>&1); new_bssid=$(echo "$st2" | sed -n "s/^bssid=//p"); '
                f'if echo "$st2" | grep -q "^wpa_state=COMPLETED" && echo "$st2" | grep -q "^ssid={target_ssid}$" '
                f'&& [ -n "$new_bssid" ] && [ "$new_bssid" != "$old_bssid" ]; then '
                f'usleep 300000 2>/dev/null || sleep 1; echo "__LINKED__"; echo "$st2"; exit 0; fi; i=$((i+1)); done; '
                f'wpa_cli -i {iface} disable_network 0 >/dev/null 2>&1; wpa_cli -i {iface} disconnect >/dev/null 2>&1; echo "__TIMEOUT__"',
            ]
        )
        rc, out, err = self._run_ssh(script, timeout=max(10.0, wait_s + 5.0))
        if rc == 3:
            LOG.warning("신호링크: %s (SSH) 무선 모드가 station이 아님 -- 안전상 SSID 변경 중단", self.host)
            return False, "not_station"
        if rc != 0:
            LOG.warning("신호링크: %s SSH wpa_cli 실패(rc=%d, out=%s, err=%s)", self.host, rc, out.strip(), err.strip())
            return False, f"ssh_rc_{rc}"
        if "__ALREADY__" in out:
            LOG.info("신호링크: %s SSID 이미 '%s' (SSH 확인) -- 변경 생략", self.host, target_ssid)
            if arp_host:
                self._flush_arp(arp_host)
            return True, "already"
        if "__LINKED__" in out:
            LOG.info("신호링크: %s SSID 고속 전환+연결 완료 ('%s', SSH wpa_cli)", self.host, target_ssid)
            if arp_host:
                self._flush_arp(arp_host)
            return True, "linked"
        if "__TIMEOUT__" in out:
            LOG.warning("신호링크: %.0fs 내 '%s' 무선 연결 실패 (다른 PC가 이미 사용 중이거나 드론 전원 꺼짐)", wait_s, target_ssid)
            return False, "timeout"
        return False, "unknown"

    def disconnect_wireless(self) -> bool:
        if not self.resolve_host(timeout=1.0):
            LOG.info("신호링크: 연결된 데이터링크 없음 -- 무선 해제 생략")
            return False
        iface = self._safe_iface()
        script = "; ".join(
            [
                f'st=$(wpa_cli -i {iface} status 2>&1) || exit 2',
                'if echo "$st" | grep -q "^mode=AP"; then exit 3; fi',
                f'echo "$st" | grep -q "^mode=station" || iwconfig {iface} 2>/dev/null | grep -q "Mode:Managed" || exit 3',
                f"wpa_cli -i {iface} disable_network 0 >/dev/null 2>&1",
                f"wpa_cli -i {iface} disconnect >/dev/null 2>&1",
                'echo "__DISCONNECTED__"',
            ]
        )
        rc, out, err = self._run_ssh(script, timeout=8.0)
        if rc == 0 and "__DISCONNECTED__" in out:
            LOG.info("신호링크: %s 무선 연결 해제 완료 (SSH wpa_cli -- 다른 PC 접속 가능)", self.host)
            return True
        LOG.warning("신호링크: %s 무선 연결 해제 실패 (rc=%s, err=%s)", self.host, rc, err.strip())
        return False

    def ensure_ssid(self, target_ssid: str, arp_host: str = "", wait_s: float = 15.0) -> tuple[bool, str]:
        if not self.resolve_host(timeout=1.0):
            return False, "no_datalink"
        if self.ssh_enabled:
            return self._ensure_ssid_ssh(target_ssid, arp_host=arp_host, wait_s=wait_s)
        return False, "ssh_disabled"

    def auto_connect_best_ssid(self, arp_host: str = "", wait_s: float = 10.0) -> str | None:
        """Scan wireless link and connect to strongest configured drone SSID when disconnected."""
        if not self.enabled or not self.ssh_enabled or not self.port_ssids:
            return None
        if not self.resolve_host(timeout=1.0):
            return None
        iface = self._safe_iface()
        allowed = set(self.port_ssids.values())
        # Check current association first; don't disturb an active drone link
        rc, st_out, _ = self._run_ssh(f"wpa_cli -i {iface} status 2>&1 || true", timeout=5.0)
        if rc == 0 and "wpa_state=COMPLETED" in st_out:
            m_ssid = re.search(r"^ssid=(.+)$", st_out, re.MULTILINE)
            return m_ssid.group(1).strip() if m_ssid else None
        # Trigger scan and pick strongest matching GIS_TOP_DRONE* SSID
        self._run_ssh(f"wpa_cli -i {iface} scan >/dev/null 2>&1 || true", timeout=5.0)
        time.sleep(2.2)
        rc, res_out, _ = self._run_ssh(f"wpa_cli -i {iface} scan_results 2>&1 || true", timeout=5.0)
        if rc != 0:
            return None
        candidates: list[tuple[int, str]] = []
        for line in res_out.splitlines():
            parts = line.split("\t")
            if len(parts) < 5:
                continue
            ssid = parts[4].strip()
            if ssid in allowed:
                try:
                    sig_lvl = int(parts[2].strip())
                except ValueError:
                    sig_lvl = -999
                candidates.append((sig_lvl, ssid))
        if not candidates:
            LOG.info("신호링크 자동탐색: 켜져 있는 드론 SSID 없음 (후보: %s)", ", ".join(sorted(allowed)))
            return None
        candidates.sort(key=lambda x: x[0], reverse=True)
        best_sig, best_ssid = candidates[0]
        LOG.info("신호링크 자동탐색: '%s' 감지 (신호=%d) -- 자동 연결 시도", best_ssid, best_sig)
        ok, _reason = self._ensure_ssid_ssh(best_ssid, arp_host=arp_host, wait_s=wait_s)
        return best_ssid if ok else None

    def _fetch_ssh(self) -> tuple[int | None, int | None]:
        iface = self._safe_iface()
        cmd = f"{self._SSH_SIGNAL_CMD}; wpa_cli -i {iface} status 2>/dev/null | grep '^freq=' || true"
        rc, out, err = self._run_ssh(cmd, timeout=5.0)
        if rc != 0:
            LOG.debug("신호링크: SSH 수신감도 읽기 실패 (rc=%s, %s)", rc, err.strip())
            return None, None
        m_freq = re.search(r"^freq=(\d+)\s*$", out, re.MULTILINE)
        freq = int(m_freq.group(1)) if m_freq else None
        m_sig = re.search(r"^\s*(-?\d+)\s+(-?\d+)", out, re.MULTILINE)
        rssi = max(int(m_sig.group(1)), int(m_sig.group(2))) if m_sig else None
        return rssi, freq

    def get_rssi(self) -> int | None:
        return self._rssi

    def get_freq(self) -> int | None:
        return self._freq

    def start(self) -> None:
        if not self.enabled or not self.hosts:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="SignalMonitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._ssh_close()

    def _run(self) -> None:
        while not self._stop.is_set():
            if not self.host and not self.resolve_host(timeout=0.8):
                time.sleep(max(1.0, self.poll_interval))
                continue
            if self.ssh_enabled:
                rssi, freq = self._fetch_ssh()
                if rssi is not None:
                    self._rssi = rssi
                if freq is not None:
                    self._freq = freq
            time.sleep(max(0.5, self.poll_interval))


# --- Wheel & RC Camera inputs (pygame) ----------------------------------------
class WheelGimbalInput:
    def __init__(self, bridge, cfg: dict):
        self.bridge = bridge
        self.cfg = cfg or {}
        self.enabled = bool(self.cfg.get("enabled", False)) and pygame is not None
        self.js = None
        self._prev_buttons: dict[int, int] = {}
        self._last_poll = 0.0
        self._interval = 1.0 / max(1.0, float(self.cfg.get("poll_hz", 20)))
        self._ca_on = False
        self._ca_hold_since = 0.0

    def poll(self, now: float) -> None:
        if not self.enabled or now - self._last_poll < self._interval:
            return
        self._last_poll = now
        try:
            if not pygame.get_init():
                pygame.init()
            if not pygame.joystick.get_init():
                pygame.joystick.init()
            pygame.event.pump()
            if self.js is None:
                match = str(self.cfg.get("device_name_match", "")).lower()
                for i in range(pygame.joystick.get_count()):
                    j = pygame.joystick.Joystick(i)
                    if not match or match in j.get_name().lower():
                        j.init()
                        self.js = j
                        LOG.info("휠 짐벌 입력 연결: %s (axes=%d, buttons=%d)", j.get_name(), j.get_numaxes(), j.get_numbuttons())
                        break
            if self.js is None:
                return
            lk = self.bridge.active_gimbal()
            if lk:
                ya = int(self.cfg.get("yaw_axis", 5))
                pa = int(self.cfg.get("pitch_axis", 4))
                dz = float(self.cfg.get("deadzone", 0.08))
                yv = _apply_deadzone(self.js.get_axis(ya), dz) if ya < self.js.get_numaxes() else 0.0
                pv = _apply_deadzone(self.js.get_axis(pa), dz) if pa < self.js.get_numaxes() else 0.0
                if self.cfg.get("invert_yaw"):
                    yv = -yv
                if self.cfg.get("invert_pitch"):
                    pv = -pv
                if yv != 0.0 or pv != 0.0:
                    lk.send_a1(a1_rate(yv * self.bridge.max_yaw_rate, pv * self.bridge.max_pitch_rate), "WHEEL")
            self._poll_buttons(lk)
        except Exception as e:
            LOG.debug("휠 입력 예외: %s", e)
            self.js = None

    def _poll_buttons(self, lk) -> None:
        if not self.js:
            return
        n = self.js.get_numbuttons()
        def pressed(key: str) -> bool:
            idx = self.cfg.get(key)
            if idx is None or idx >= n:
                return False
            cur = self.js.get_button(int(idx))
            prev = self._prev_buttons.get(int(idx), 0)
            self._prev_buttons[int(idx)] = cur
            return cur == 1 and prev == 0

        if lk:
            if pressed("center_button"):
                lk.send_a1(a1_mode(PITCH_MODE_HOME), "WHEEL_CENTER")
            if pressed("zoom_in_button"):
                lk.set_zoom(1)
            if pressed("zoom_out_button"):
                lk.set_zoom(-1)
            if pressed("eo_ir_button"):
                self.bridge.toggle_sensor(lk)
        fc = self.bridge.fc
        if fc:
            if pressed("mode_rtl_button"):
                fc.send_set_mode(PX4_MODE_RTL, "WHEEL_RTL")
            if pressed("mode_gps_button"):
                fc.send_set_mode(PX4_MODE_GPS, "WHEEL_GPS")
            if pressed("mode_althold_button"):
                fc.send_set_mode(PX4_MODE_ALTHOLD, "WHEEL_ALTHOLD")
            if pressed("mode_stabilize_button"):
                fc.send_set_mode(PX4_MODE_STABILIZE, "WHEEL_STABILIZE")
            if pressed("mode_mission_button"):
                fc.send_set_mode(PX4_MODE_MISSION, "WHEEL_MISSION")
            if pressed("collision_avoid_button"):
                self._ca_on = not self._ca_on
                fc.send_param_set(PX4_PARAM_CP_DIST, PX4_CP_DIST_ON if self._ca_on else PX4_CP_DIST_OFF, "WHEEL_CA")


class RcCameraInput:
    def __init__(self, bridge, cfg: dict):
        self.bridge = bridge
        self.cfg = cfg or {}
        self.enabled = bool(self.cfg.get("enabled", False)) and pygame is not None
        self.js = None
        self._last_poll = 0.0
        self._interval = 1.0 / max(1.0, float(self.cfg.get("poll_hz", 20)))
        self._profile = dict(self.cfg)
        self._last_zoom = 0.0

    def _apply_profile(self, name: str) -> None:
        self._profile = dict(self.cfg)
        for key, prof in (self.cfg.get("device_profiles", {}) or {}).items():
            if key.lower() in name.lower() and isinstance(prof, dict):
                self._profile.update(prof)
                break

    def poll(self, now: float) -> None:
        if not self.enabled or now - self._last_poll < self._interval:
            return
        self._last_poll = now
        try:
            if not pygame.get_init():
                pygame.init()
            if not pygame.joystick.get_init():
                pygame.joystick.init()
            pygame.event.pump()
            if self.js is None:
                tokens = [t.strip().lower() for t in str(self.cfg.get("device_name_match", "")).split(",") if t.strip()]
                for i in range(pygame.joystick.get_count()):
                    j = pygame.joystick.Joystick(i)
                    nm = j.get_name()
                    if not tokens or any(t in nm.lower() for t in tokens):
                        j.init()
                        self.js = j
                        self._apply_profile(nm)
                        LOG.info("조종기 카메라 입력 연결: %s (axes=%d, buttons=%d)", nm, j.get_numaxes(), j.get_numbuttons())
                        break
            if self.js is None:
                return
            lk = self.bridge.active_gimbal()
            if not lk:
                return
            za = self._profile.get("zoom_axis")
            if za is not None and int(za) < self.js.get_numaxes():
                zv = _apply_deadzone(self.js.get_axis(int(za)), float(self._profile.get("zoom_deadzone", 0.08)))
                if self._profile.get("invert_zoom"):
                    zv = -zv
                if abs(zv - self._last_zoom) > 0.05 or (zv == 0.0 and self._last_zoom != 0.0):
                    lk.send_frame(zoom_axis_frame(zv), "RC_ZOOM")
                    self._last_zoom = zv
            pa = self._profile.get("pitch_axis")
            if pa is not None and int(pa) < self.js.get_numaxes():
                pv = _apply_deadzone(self.js.get_axis(int(pa)), float(self._profile.get("pitch_deadzone", 0.08)))
                if self._profile.get("invert_pitch"):
                    pv = -pv
                if pv != 0.0:
                    lk.send_a1(a1_rate(0.0, pv * float(self._profile.get("pitch_rate_dps", 15.0))), "RC_PITCH")
        except Exception as e:
            LOG.debug("조종기 입력 예외: %s", e)
            self.js = None


# --- Bridge (UDP <-> QGC + GimbalLinks + FcModeLink + SignalMonitor) ----------
class Bridge:
    def __init__(self, cfg: dict, debug: bool = False):
        self.cfg = cfg
        self.debug = debug
        self.sysid = int(cfg.get("sysid", 1))
        self.qgc_host = _resolve_ip(str(cfg.get("qgc_host", "127.0.0.1")))
        self.qgc_port = int(cfg.get("qgc_port", 14550))
        self.local_port = int(cfg.get("local_port", 14555))
        self.qgc_timeout_s = float(cfg.get("qgc_timeout_s", 10.0))
        self.max_yaw_rate = float(cfg.get("max_yaw_rate_dps", 15.0))
        self.max_pitch_rate = float(cfg.get("max_pitch_rate_dps", 15.0))
        self.status_interval_s = float(cfg.get("status_interval_s", 30.0))
        self.rtsp_port = int(cfg.get("rtsp_port", 554))
        self.default_active = int(cfg.get("default_active", 154))
        self._sensor_idx = 0
        self._cam_stream_sent_ip: str | None = None
        self._last_pitchyaw_log_t = 0.0

        self.terrain = TerrainProvider(DEM_DIR)
        self.sim_gps = SimGps(int(cfg.get("sim_gps_port", 0)))
        self.fc = FcModeLink(cfg.get("fc_mode_link", {}))
        self.fc.terrain = self.terrain
        self.fc.sim_gps = self.sim_gps
        osd_cfg = cfg.get("camera_osd", {}) or {}
        self.fc.height_ref = str(osd_cfg.get("height_ref", "home"))
        self.fc.camera_send_velocity = bool(osd_cfg.get("send_velocity", False))
        self.fc.camera_send_attitude = bool(osd_cfg.get("send_attitude", True))

        self.signal_mon = SignalMonitor(cfg.get("signal_link", {}))
        self.gimbals: list[GimbalLink] = []
        for g in resolve_gimbals(cfg):
            lk = GimbalLink(
                compid=int(g["compid"]),
                ip=g["ip"],
                port=int(g["port"]),
                name=g["name"],
                poll_hz=float(cfg.get("gimbal_poll_hz", 5)),
                debug=debug,
                candidates=g["candidates"],
            )
            lk._osd_cfg = osd_cfg
            lk._reset_zoom_on_start = bool(cfg.get("reset_zoom_on_start", True))
            lk.fc_paired = not self.fc.enabled
            self.gimbals.append(lk)

        self.sock: socket.socket | None = None
        self.parser = mav.MAVLink(None) if mav else None
        if self.parser:
            self.parser.robust_parsing = True
        self.tx_mav = mav.MAVLink(None, srcSystem=self.sysid, srcComponent=self.default_active) if mav else None
        self.qgc_addr: tuple[str, int] = (self.qgc_host, self.qgc_port)
        self.qgc_last_rx = 0.0
        self.n_rx = 0
        self.n_tx = 0
        self.wheel = WheelGimbalInput(self, cfg.get("wheel_gimbal", {}))
        self.rc = RcCameraInput(self, cfg.get("rc_camera_input", {}))

        self.fc.on_state_change = self._on_fc_state_change
        self.fc.on_fc_reply = self._forward_fc_reply

    def active_gimbal(self) -> GimbalLink | None:
        for g in self.gimbals:
            if g.compid == self.default_active:
                return g
        return self.gimbals[0] if self.gimbals else None

    def toggle_sensor(self, lk: GimbalLink) -> None:
        seq = (SENSOR_EO1, SENSOR_IR, SENSOR_EO1_IR_PIP, SENSOR_IR_EO1_PIP)
        self._sensor_idx = (self._sensor_idx + 1) % len(seq)
        lk.send_sensor_select(seq[self._sensor_idx], "SENSOR_TOGGLE")

    def _on_fc_state_change(self, connected: bool) -> None:
        for lk in self.gimbals:
            lk.fc_paired = connected
            idx = self.fc.fixed_candidate_index if self.fc.fixed_candidate_index is not None else self.fc.fc_candidate_index
            if connected and idx is not None and 0 <= idx < len(lk.candidates):
                lk.set_active_candidate(lk.candidates[idx])

    def _forward_fc_reply(self, buf: bytes) -> None:
        if self.sock and self.qgc_addr:
            try:
                self.sock.sendto(buf, self.qgc_addr)
                self.n_tx += 1
            except OSError:
                pass

    def _send_mav(self, msg, compid: int | None = None) -> None:
        if not self.sock or not self.tx_mav:
            return
        self.tx_mav.srcComponent = compid if compid is not None else self.default_active
        try:
            self.sock.sendto(msg.pack(self.tx_mav), self.qgc_addr)
            self.n_tx += 1
        except OSError:
            pass

    def watch_stdin_for_stop(self) -> None:
        def _reader():
            try:
                if os.name == "nt":
                    # Windows pipes do not support select.select() on file descriptors.
                    while not _STOP_EVENT.is_set():
                        chunk = sys.stdin.buffer.read(1)
                        if not chunk:
                            LOG.info("부모 프로세스 stdin EOF 감지 -- 안전 종료 시작")
                            _STOP_EVENT.set()
                            return
                else:
                    fd = sys.stdin.fileno()
                    while not _STOP_EVENT.is_set():
                        r, _, _ = select.select([fd], [], [], 0.25)
                        if r:
                            chunk = os.read(fd, 1)
                            if not chunk:
                                LOG.info("부모 프로세스 stdin EOF 감지 -- 안전 종료 시작")
                                _STOP_EVENT.set()
                                return
            except Exception:
                _STOP_EVENT.set()

        threading.Thread(target=_reader, name="StdinWatch", daemon=True).start()

    def _send_camera_info(self, lk: GimbalLink) -> None:
        self._send_mav(
            self.tx_mav.camera_information_encode(
                int(time.monotonic() * 1000) & 0xFFFFFFFF,
                _uint8_32("Viewpro"),
                _uint8_32(lk.name),
                1,
                0.0,
                0.0,
                0.0,
                1920,
                1080,
                0,
                CAMERA_CAP_TRACKING,
                1,
                b"",
                1,
                1,
            ),
            compid=100,
        )

    def _send_video_stream_info(self, lk: GimbalLink) -> None:
        ip = lk.active_candidate[0] if lk.active_candidate else lk.ip
        uri = f"rtsp://{ip}:{self.rtsp_port}/live"
        self._send_mav(
            self.tx_mav.video_stream_information_encode(
                1,
                1,
                mav.VIDEO_STREAM_TYPE_RTSP,
                mav.VIDEO_STREAM_STATUS_FLAGS_RUNNING,
                30.0,
                1920,
                1080,
                4000,
                0,
                80,
                b"A10T",
                uri.encode("ascii")[:160],
                mav.VIDEO_STREAM_ENCODING_H264,
                1,
            ),
            compid=100,
        )
        LOG.info("[CAM] VIDEO_STREAM_INFORMATION uri=%s (connected=%s)", uri, lk.connected)

    def _handle_qgc_msg(self, m) -> None:
        mt = m.get_type()
        lk = self.active_gimbal()
        if not lk:
            return
        if mt == "COMMAND_LONG":
            cmd = m.command
            if cmd == mav.MAV_CMD_REQUEST_MESSAGE:
                mid = int(m.param1)
                ack_comp = lk.compid
                handled = False
                if mid == mav.MAVLINK_MSG_ID_GIMBAL_MANAGER_INFORMATION:
                    self._send_mav(
                        self.tx_mav.gimbal_manager_information_encode(
                            int(time.monotonic() * 1000) & 0xFFFFFFFF,
                            GIMBAL_CAP,
                            1,
                            math.radians(-45.0),
                            math.radians(45.0),
                            math.radians(-90.0),
                            math.radians(25.0),
                            math.radians(-170.0),
                            math.radians(170.0),
                        ),
                        compid=lk.compid,
                    )
                    handled = True
                elif mid == mav.MAVLINK_MSG_ID_CAMERA_INFORMATION:
                    ack_comp = 100
                    self._send_camera_info(lk)
                    handled = True
                elif mid == mav.MAVLINK_MSG_ID_CAMERA_SETTINGS:
                    ack_comp = 100
                    self._send_mav(
                        self.tx_mav.camera_settings_encode(
                            int(time.monotonic() * 1000) & 0xFFFFFFFF,
                            mav.CAMERA_MODE_VIDEO,
                            lk.reported_zoom_pct(),
                            float("nan"),
                            1,
                        ),
                        compid=100,
                    )
                    handled = True
                elif mid == mav.MAVLINK_MSG_ID_VIDEO_STREAM_INFORMATION:
                    ack_comp = 100
                    self._send_video_stream_info(lk)
                    handled = True
                if handled:
                    self._send_mav(
                        self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()),
                        compid=ack_comp,
                    )
            elif cmd == mav.MAV_CMD_REQUEST_CAMERA_INFORMATION:
                self._send_camera_info(lk)
                self._send_mav(
                    self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()),
                    compid=100,
                )
            elif cmd == mav.MAV_CMD_REQUEST_VIDEO_STREAM_INFORMATION:
                self._send_video_stream_info(lk)
                self._send_mav(
                    self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()),
                    compid=100,
                )
            elif cmd == mav.MAV_CMD_DO_GIMBAL_MANAGER_CONFIGURE:
                p1 = float(m.param1) if math.isfinite(m.param1) else -1.0
                p2 = float(m.param2) if math.isfinite(m.param2) else -1.0
                src_s, src_c = m.get_srcSystem(), m.get_srcComponent()
                if p1 == -3.0 or p2 == -3.0:
                    if lk.primary_sysid == src_s and lk.primary_compid == src_c:
                        lk.primary_sysid = 0
                        lk.primary_compid = 0
                elif p1 == -2.0 or p2 == -2.0:
                    lk.primary_sysid = src_s
                    lk.primary_compid = src_c
                else:
                    if p1 >= 0.0:
                        lk.primary_sysid = int(p1)
                    if p2 >= 0.0:
                        lk.primary_compid = int(p2)
                self._send_mav(
                    self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, src_s, src_c),
                    compid=lk.compid,
                )
                LOG.info("[GIMBAL] CONFIGURE(1001) p1=%.0f p2=%.0f -> primary=(%d,%d)", p1, p2, lk.primary_sysid, lk.primary_compid)
                t_ms = int(time.monotonic() * 1000) & 0xFFFFFFFF
                flags = mav.GIMBAL_DEVICE_FLAGS_YAW_IN_VEHICLE_FRAME
                self._send_mav(
                    self.tx_mav.gimbal_manager_status_encode(t_ms, flags, 1, lk.primary_sysid, lk.primary_compid, 0, 0),
                    compid=lk.compid,
                )
            elif cmd == mav.MAV_CMD_DO_GIMBAL_MANAGER_PITCHYAW:
                self._send_mav(
                    self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()),
                    compid=lk.compid,
                )
                pitch, yaw = float(m.param1), float(m.param2)
                now_log = time.monotonic()
                if now_log - self._last_pitchyaw_log_t >= 1.0:
                    self._last_pitchyaw_log_t = now_log
                    LOG.info(
                        "[GIMBAL] PITCHYAW(1000) tc=%d p=%.1f y=%.1f pr=%.1f yr=%.1f",
                        m.target_component,
                        pitch,
                        yaw,
                        float(m.param3),
                        float(m.param4),
                    )
                if math.isfinite(pitch) and math.isfinite(yaw):
                    lk.goto_angle(yaw, pitch)
                elif math.isfinite(m.param3) or math.isfinite(m.param4):
                    lk.send_a1(a1_rate(float(m.param4) if math.isfinite(m.param4) else 0.0, float(m.param3) if math.isfinite(m.param3) else 0.0), "QGC_RATE")
            elif cmd == mav.MAV_CMD_IMAGE_START_CAPTURE:
                lk.send_c1(c1_word(CMD_TAKE_PICTURE), "PHOTO")
                self._send_mav(self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()), compid=100)
            elif cmd == mav.MAV_CMD_VIDEO_START_CAPTURE:
                lk.send_c1(c1_word(CMD_REC_START), "REC_START")
                self._send_mav(self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()), compid=100)
            elif cmd == mav.MAV_CMD_VIDEO_STOP_CAPTURE:
                lk.send_c1(c1_word(CMD_REC_STOP), "REC_STOP")
                self._send_mav(self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()), compid=100)
            elif cmd == mav.MAV_CMD_SET_CAMERA_ZOOM:
                self._send_mav(self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()), compid=100)
                ztype = int(round(float(m.param1))) if math.isfinite(m.param1) else mav.ZOOM_TYPE_CONTINUOUS
                zval = float(m.param2) if math.isfinite(m.param2) else 0.0
                LOG.info("[CAM] ZOOM type=%d val=%.1f (reported=%.1f%%)", ztype, zval, lk.reported_zoom_pct())
                if ztype == mav.ZOOM_TYPE_RANGE:
                    lk.set_zoom_range(zval)
                elif ztype == mav.ZOOM_TYPE_STEP:
                    direction = 1 if zval > 0 else (-1 if zval < 0 else 0)
                    lk.set_zoom_timed(direction, 0.25)
                else:
                    lk.set_zoom(1 if zval > 0 else (-1 if zval < 0 else 0))
            elif cmd == mav.MAV_CMD_SET_MESSAGE_INTERVAL:
                tc = int(m.target_component)
                if tc in (100, lk.compid, 0):
                    ack_comp = tc if tc in (100, lk.compid) else 100
                    msg_id = int(round(float(m.param1))) if math.isfinite(m.param1) else -1
                    interval_us = float(m.param2) if math.isfinite(m.param2) else 0.0
                    self._send_mav(
                        self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()),
                        compid=ack_comp,
                    )
                    LOG.info("[CAM/GIMBAL] SET_MESSAGE_INTERVAL(511) tc=%d msg=%d us=%.0f", tc, msg_id, interval_us)
            elif cmd == mav.MAV_CMD_CAMERA_TRACK_POINT:
                self._send_mav(self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()), compid=100)
                p1, p2 = float(m.param1), float(m.param2)
                LOG.info("[CAM] TRACK_POINT x=%.3f y=%.3f", p1, p2)
                lk.send_track_point(p1, p2)
            elif cmd == mav.MAV_CMD_CAMERA_TRACK_RECTANGLE:
                self._send_mav(self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()), compid=100)
                p1, p2, p3, p4 = float(m.param1), float(m.param2), float(m.param3), float(m.param4)
                LOG.info("[CAM] TRACK_RECT (%.3f,%.3f)-(%.3f,%.3f)", p1, p2, p3, p4)
                lk.send_track_rect(p1, p2, p3, p4)
            elif cmd == mav.MAV_CMD_CAMERA_STOP_TRACKING:
                self._send_mav(self.tx_mav.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()), compid=100)
                LOG.info("[CAM] TRACK_STOP")
                lk.send_stop_track()
        elif mt == "GIMBAL_MANAGER_SET_PITCHYAW":
            if math.isfinite(m.pitch) and math.isfinite(m.yaw):
                lk.goto_angle(math.degrees(m.yaw), math.degrees(m.pitch))
            elif math.isfinite(m.pitch_rate) or math.isfinite(m.yaw_rate):
                yr = math.degrees(m.yaw_rate) if math.isfinite(m.yaw_rate) else 0.0
                pr = math.degrees(m.pitch_rate) if math.isfinite(m.pitch_rate) else 0.0
                lk.send_a1(a1_rate(yr, pr), "GIMBAL_RATE")

    def report(self) -> None:
        qgc_ok = "연결됨" if (time.time() - self.qgc_last_rx <= self.qgc_timeout_s and self.qgc_last_rx > 0) else "대기중"
        LOG.info("-" * 68)
        LOG.info("[공유링크] sysid=%d UDP:%d -> %s:%d (실제:%s:%d)  QGC=%s  수신=%d 송신=%d", self.sysid, self.local_port, self.qgc_host, self.qgc_port, self.qgc_addr[0], self.qgc_addr[1], qgc_ok, self.n_rx, self.n_tx)
        for lk in self.gimbals:
            LOG.info(lk.stats())
        fc_str = f"{self.fc.fc_addr[0]}:{self.fc.fc_addr[1]}" if self.fc.fc_addr else "미확정"
        now_r = time.time()
        dt_ds = max(1e-3, now_r - self.fc._dist_report_t)
        ds_cnt = self.fc.n_dist_sensor
        ds_hz = ds_cnt / dt_ds
        self.fc.n_dist_sensor = 0
        self.fc._dist_report_t = now_r
        LOG.info(
            "   [FC] %s  RX바이트=%d TX=%d(%d바이트)  QGC로 응답 전달=%d  DISTANCE_SENSOR=%.1fHz(%d)",
            fc_str,
            self.fc.n_rx_bytes,
            self.fc.n_tx,
            self.fc.n_tx_bytes,
            self.fc.n_fwd,
            ds_hz,
            ds_cnt,
        )
        LOG.info("-" * 68)

    def run(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.sock.bind(("0.0.0.0", self.local_port))
        except OSError as e:
            if e.errno == errno.EADDRINUSE:
                LOG.critical("UDP 포트 %d 사용 중 -- 종료", self.local_port)
                sys.exit(98)
            raise
        self.sock.setblocking(False)
        LOG.info("====================================================================")
        LOG.info("  링크 [공유링크]  sysid=%d  UDP 수신:%d  QGC:%s:%d  짐벌: %s", self.sysid, self.local_port, self.qgc_host, self.qgc_port, ", ".join(f"{g.name}/{g.ip}:{g.port}" for g in self.gimbals))
        LOG.info("로그 파일: %s", LOG_PATH)
        LOG.info("====================================================================")

        self.fc.start()
        self.fc.trigger_fast_probe(10.0)
        self.signal_mon.start()
        for lk in self.gimbals:
            lk.start()

        last_hb = 0.0
        last_att = 0.0
        last_osd = 0.0
        last_rep = 0.0
        last_auto_ssid = time.time() - 3.0  # try first auto-SSID scan ~3s after boot if still no FC
        auto_ssid_busy = threading.Event()
        can_auto_ssid = bool(
            self.fc.enabled
            and not self.fc.multi
            and self.fc.fixed_candidate_index is None
            and len(self.fc.candidates) > 1
            and self.signal_mon.enabled
            and self.signal_mon.ssh_enabled
        )
        osd_hz = float((self.cfg.get("camera_osd", {}) or {}).get("gps_feed_hz", 5.0))
        osd_period = 1.0 / max(0.5, osd_hz)

        try:
            while not _STOP_EVENT.is_set():
                now = time.time()
                # QGC UDP receive
                for _ in range(100):
                    try:
                        data, addr = self.sock.recvfrom(4096)
                    except BlockingIOError:
                        break
                    except OSError:
                        break
                    self.qgc_addr = addr
                    self.qgc_last_rx = now
                    self.n_rx += 1
                    if self.parser:
                        msgs = self.parser.parse_buffer(data) or []
                        target_sid = 0
                        skip_fc_fwd = False
                        gimbal_comps = {g.compid for g in self.gimbals}
                        for m in msgs:
                            if m.get_type() != "BAD_DATA":
                                try:
                                    self._handle_qgc_msg(m)
                                except Exception as e:
                                    LOG.warning("QGC 메시지 처리 오류 (%s): %s", m.get_type(), e)
                                ts = getattr(m, "target_system", 0)
                                tc = getattr(m, "target_component", 0)
                                if tc in gimbal_comps or tc == 100:
                                    skip_fc_fwd = True
                                if ts and target_sid == 0:
                                    target_sid = int(ts)
                        if not skip_fc_fwd:
                            self.fc.forward_from_qgc(data, target_sid)

                self.fc.poll()
                self.fc.service(now)
                if (
                    can_auto_ssid
                    and self.fc.fc_addr is None
                    and not auto_ssid_busy.is_set()
                    and (now - last_auto_ssid) >= 8.0
                ):
                    last_auto_ssid = now
                    auto_ssid_busy.set()
                    arp_ip = self.fc.candidates[0][0] if self.fc.candidates else ""

                    def _auto_scan_worker(_arp: str = arp_ip) -> None:
                        try:
                            ssid = self.signal_mon.auto_connect_best_ssid(arp_host=_arp, wait_s=10.0)
                            if ssid:
                                self.fc.trigger_fast_probe(10.0)
                        except Exception as exc:
                            LOG.debug("신호링크 자동탐색 오류: %s", exc)
                        finally:
                            auto_ssid_busy.clear()

                    threading.Thread(target=_auto_scan_worker, name="AutoSsidScan", daemon=True).start()
                self.sim_gps.poll(now)
                self.wheel.poll(now)
                self.rc.poll(now)

                lk_cur = self.active_gimbal()
                if self.fc.fc_addr is not None or not self.fc.enabled:
                    if lk_cur and lk_cur.connected:
                        if self._cam_stream_sent_ip != lk_cur.ip:
                            self._send_video_stream_info(lk_cur)
                            self._cam_stream_sent_ip = lk_cur.ip
                    else:
                        self._cam_stream_sent_ip = None

                # Heartbeats & gimbal status to QGC (only after FC link is active to avoid phantom components during reboot)
                if now - last_hb >= 1.0:
                    last_hb = now
                    t_ms_hb = int(time.monotonic() * 1000) & 0xFFFFFFFF
                    if self.fc.fc_addr is not None or not self.fc.enabled:
                        for lk in self.gimbals:
                            self._send_mav(self.tx_mav.heartbeat_encode(mav.MAV_TYPE_GIMBAL, mav.MAV_AUTOPILOT_INVALID, 0, 0, mav.MAV_STATE_ACTIVE), compid=lk.compid)
                            if lk.connected:
                                self._send_mav(
                                    self.tx_mav.gimbal_manager_information_encode(
                                        t_ms_hb,
                                        GIMBAL_CAP,
                                        1,
                                        math.radians(-45.0),
                                        math.radians(45.0),
                                        math.radians(-90.0),
                                        math.radians(25.0),
                                        math.radians(-170.0),
                                        math.radians(170.0),
                                    ),
                                    compid=lk.compid,
                                )
                        lk0 = self.active_gimbal()
                        if lk0 and lk0.connected:
                            self._send_mav(self.tx_mav.heartbeat_encode(mav.MAV_TYPE_CAMERA, mav.MAV_AUTOPILOT_INVALID, 0, 0, mav.MAV_STATE_ACTIVE), compid=100)
                            self._send_mav(
                                self.tx_mav.camera_settings_encode(
                                    t_ms_hb,
                                    mav.CAMERA_MODE_VIDEO,
                                    lk0.reported_zoom_pct(),
                                    float("nan"),
                                    1,
                                ),
                                compid=100,
                            )
                            if self._cam_stream_sent_ip != lk0.ip:
                                self._send_video_stream_info(lk0)
                                self._cam_stream_sent_ip = lk0.ip
                        else:
                            self._cam_stream_sent_ip = None
                    rssi = self.signal_mon.get_rssi()
                    if rssi is not None:
                        scaled = max(0, min(254, int(round((rssi + 110) * 2.5))))
                        self._send_mav(self.tx_mav.radio_status_encode(scaled, scaled, 0, 0, 0, 0, 0), compid=100)

                if now - last_att >= 0.2:
                    last_att = now
                    for lk in self.gimbals:
                        if lk.connected:
                            t_ms = int(time.monotonic() * 1000) & 0xFFFFFFFF
                            flags = mav.GIMBAL_DEVICE_FLAGS_YAW_IN_VEHICLE_FRAME
                            q = euler_to_quat(math.radians(lk.roll), math.radians(lk.pitch), math.radians(lk.yaw))
                            self._send_mav(
                                self.tx_mav.gimbal_manager_status_encode(t_ms, flags, 1, lk.primary_sysid, lk.primary_compid, 0, 0),
                                compid=lk.compid,
                            )
                            self._send_mav(
                                self.tx_mav.gimbal_device_attitude_status_encode(
                                    0, 0, t_ms, flags, q, 0.0, 0.0, 0.0, 0, 0.0, 0.0, 1
                                ),
                                compid=lk.compid,
                            )

                if now - last_osd >= osd_period:
                    last_osd = now
                    frm = self.fc.camera_gps_frame(now)
                    if frm:
                        for lk in self.gimbals:
                            if lk.connected:
                                lk.send_frame(frm, "OSD_GPS")

                if now - last_rep >= self.status_interval_s:
                    last_rep = now
                    self.report()

                time.sleep(0.01)
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        LOG.info("브리지 안전 종료 시작...")
        for lk in self.gimbals:
            lk.stop()
        self.signal_mon.stop()
        self.fc.stop()
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        self.terrain.dem.close()
        LOG.info("안전 종료 완료")


# --- CLI Helpers --------------------------------------------------------------
def tcp_probe(ip: str, port: int, timeout: float = 1.5) -> tuple[bool, str]:
    t0 = time.monotonic()
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True, f"{int((time.monotonic() - t0) * 1000)}ms"
    except OSError as e:
        return False, str(e)


def selftest(cfg: dict, cfg_err: str | None) -> int:
    print(f"=== GD-GCS ND401 Bridge Self-Test (v{VERSION}) ===")
    print(f"Platform    : {sys.platform} (Python {sys.version.split()[0]})")
    print(f"Config      : {CONFIG_PATH} ({'ERROR: ' + cfg_err if cfg_err else 'OK'})")
    print(f"Log path    : {LOG_PATH}")
    print(f"DEM dir     : {DEM_DIR}")
    print(f"pymavlink   : {'OK' if mav else 'MISSING (' + str(MAV_IMPORT_ERROR) + ')'}")
    print(f"pygame      : {'OK' if pygame else 'MISSING (' + str(PYGAME_IMPORT_ERROR) + ')'}")
    print(f"paramiko    : {'OK' if paramiko else 'MISSING (will fallback to /usr/bin/ssh)'}")

    # Verify Viewpro framing & checksum round-trip
    f_hb = HEARTBEAT_FRAME
    assert vl_checksum_ok(f_hb), "HEARTBEAT_FRAME checksum failed"
    f_ahrs = m_ahrs_frame(375000000, 1275000000, 60000, 10000, 0.0, 0.0, 90.0)
    assert vl_checksum_ok(f_ahrs), "m_ahrs_frame checksum failed"
    print(f"Framing     : OK (HB={hx(f_hb)}, AHRS len={len(f_ahrs)}B)")

    # Verify DEM tile lookup against index.json
    dem = DemTiles(DEM_DIR)
    dem_ok = False
    idx_path = os.path.join(DEM_DIR, "index.json")
    if os.path.isfile(idx_path):
        with open(idx_path, "r", encoding="utf-8") as fh:
            checks = json.load(fh).get("checks", [])
        sample = [c for c in checks if 37 <= c["lat"] < 38 and 127 <= c["lon"] < 128]
        if sample:
            c = sample[0]
            h = dem.elevation(c["lat"], c["lon"])
            print(f"DEM tile    : lat={c['lat']}, lon={c['lon']} -> {h} m (expected ~{c['h']:.1f} m)")
            dem_ok = h is not None
    dem.close()
    if not dem_ok:
        print("DEM tile    : SKIP/WARN (no check tile found)")

    # Probe local UDP port availability
    local_port = int(cfg.get("local_port", 14555))
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.bind(("0.0.0.0", local_port))
        print(f"UDP :{local_port}  : AVAILABLE")
    except OSError as e:
        print(f"UDP :{local_port}  : BUSY ({e})")
    finally:
        s.close()

    # Probe gimbal candidates (non-fatal offline)
    for g in resolve_gimbals(cfg):
        for ip, port in g["candidates"][:1]:
            ok, info = tcp_probe(ip, port, timeout=0.6)
            print(f"Gimbal {g['name']:4s} : {ip}:{port} -> {'REACHABLE ' + info if ok else 'offline (' + info + ')'}")

    # Probe datalink hosts (non-fatal offline)
    sig = SignalMonitor(cfg.get("signal_link", {}))
    host = sig.resolve_host(timeout=0.5)
    print(f"Datalink    : {host if host else 'offline (candidates: ' + ', '.join(sig.hosts) + ')'}")

    return 0 if (mav is not None and cfg_err is None) else 1


def _arg_value(name: str) -> str | None:
    argv = sys.argv[1:]
    for i, a in enumerate(argv):
        if a == name and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return None


def _parse_port_arg(raw: str, cfg: dict) -> tuple[str | None, int]:
    s = raw.strip()
    if ":" in s:
        h, _, p_str = s.rpartition(":")
        return (h.strip() or None), int(p_str.strip())
    return None, int(s)


def set_ssid_for_port_cli(cfg: dict, raw_port: str, wait_s: float) -> int:
    arp_host, port = _parse_port_arg(raw_port, cfg)
    sig = SignalMonitor(cfg.get("signal_link", {}))
    target = sig.ssid_for_port(port)
    if not target:
        LOG.error("포트 %d에 매핑된 SSID가 없습니다.", port)
        return 2
    ok, reason = sig.ensure_ssid(target, arp_host=arp_host or "", wait_s=wait_s)
    if ok:
        return 0
    if reason == "no_datalink":
        LOG.info("신호링크: 데이터링크 미감지 -- 직접 IP 연결로 계속 진행")
        return 20
    if reason == "timeout":
        return 10
    return 1


def disconnect_datalink_cli(cfg: dict) -> int:
    sig = SignalMonitor(cfg.get("signal_link", {}))
    sig.disconnect_wireless()
    arp_host = ""
    cands = (cfg.get("fc_mode_link", {}) or {}).get("candidates", [])
    if cands and ":" in cands[0]:
        arp_host = cands[0].split(":", 1)[0]
    if arp_host:
        sig._flush_arp(arp_host)
    return 0


def main() -> None:
    args = [a.lower() for a in sys.argv[1:]]
    want_selftest = "--selftest" in args or "-t" in args
    want_debug = "--debug" in args or "-d" in args
    stop_on_eof = "--stop-on-stdin-eof" in args
    want_disconnect = "--disconnect-datalink" in args
    want_multi = "--multi" in args
    ssid_port = _arg_value("--set-ssid-port")
    wait_raw = _arg_value("--wait")
    qgc_port_raw = _arg_value("--qgc-port")
    fc_raw = _arg_value("--fc")

    cfg, cfg_err, created = load_config()
    if qgc_port_raw:
        cfg["qgc_port"] = int(qgc_port_raw)
    if want_multi:
        cfg.setdefault("fc_mode_link", {})["multi"] = True
    elif fc_raw:
        orig_cands = list((cfg.get("fc_mode_link", {}) or {}).get("candidates", []))
        fc_cfg = cfg.setdefault("fc_mode_link", {})
        fc_cfg["candidates"] = [fc_raw]
        fc_cfg["multi"] = False
        if fc_raw in orig_cands:
            fc_cfg["fixed_candidate_index"] = orig_cands.index(fc_raw)
    debug = want_debug or bool(cfg.get("debug", False))

    setup_log(debug)
    install_signal_handlers()
    log_banner(sys.argv[1:])

    if created:
        LOG.warning("config.json이 없어 기본값으로 새로 만들었습니다: %s", CONFIG_PATH)
    if cfg_err:
        LOG.error("설정 문제: %s", cfg_err)

    if want_disconnect:
        sys.exit(disconnect_datalink_cli(cfg))

    if ssid_port:
        wait_s = float(wait_raw) if wait_raw else 15.0
        sys.exit(set_ssid_for_port_cli(cfg, ssid_port, wait_s))

    if want_selftest:
        set_title("GD-GCS ND401 브리지 - 진단")
        sys.exit(selftest(cfg, cfg_err))

    if mav is None:
        LOG.critical("pymavlink를 불러올 수 없어 브리지를 시작할 수 없습니다: %s", MAV_IMPORT_ERROR)
        sys.exit(1)

    set_title("GD-GCS ND401 브리지")
    bridge = Bridge(cfg, debug=debug)
    if stop_on_eof:
        bridge.watch_stdin_for_stop()
    bridge.run()


if __name__ == "__main__":
    main()
