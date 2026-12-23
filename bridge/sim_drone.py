#!/usr/bin/env python3
"""Virtual ND401 PX4 drone simulator for GD-GCS testing.

Streams realistic MAVLink v2 telemetry straight to GD-GCS UDP port 14550
(or any custom --target host:port). Supports 1..3 simultaneous drones.
"""

from __future__ import annotations

import argparse
import math
import signal
import socket
import sys
import time
from pymavlink.dialects.v20 import common as mav

STOP = False


def _on_sig(_signum, _frame):
    global STOP
    STOP = True


class VirtualDrone:
    def __init__(self, sysid: int, base_lat: float, base_lon: float, orbit_radius_m: float = 40.0):
        self.sysid = sysid
        self.base_lat = base_lat
        self.base_lon = base_lon
        self.orbit_radius_m = orbit_radius_m
        self.phase = (sysid - 1) * (2.0 * math.pi / 3.0)
        self.armed = False
        self.alt_m = 35.0 if sysid == 1 else (45.0 if sysid == 2 else 55.0)
        self.ground_msl_m = 18.0
        self.custom_mode = (3 << 16)  # PX4 POSCTL
        self.battery_pct = 95 - (sysid - 1) * 4
        self.voltage_mv = 24400 - (sysid - 1) * 200
        self.t0 = time.monotonic()

        self.enc = mav.MAVLink(None, srcSystem=sysid, srcComponent=mav.MAV_COMP_ID_AUTOPILOT1)
        self.gimbal_enc = mav.MAVLink(None, srcSystem=sysid, srcComponent=154)
        self.gimbal_pitch_deg = -25.0
        self.gimbal_yaw_deg = 0.0
        self.gimbal_primary_sysid = 0
        self.gimbal_primary_compid = 0
        self.parser = mav.MAVLink(None)
        self.parser.robust_parsing = True

        self.params = [
            ("MAV_SYS_ID", float(sysid), mav.MAV_PARAM_TYPE_INT32),
            ("SYS_AUTOSTART", 4001.0, mav.MAV_PARAM_TYPE_INT32),
            ("COM_ARM_CHK_ESCS", 0.0, mav.MAV_PARAM_TYPE_INT32),
            ("CP_DIST", 5.0, mav.MAV_PARAM_TYPE_REAL32),
            ("BAT1_N_CELLS", 6.0, mav.MAV_PARAM_TYPE_INT32),
            ("MPC_XY_CRUISE", 5.0, mav.MAV_PARAM_TYPE_REAL32),
            ("RTL_RETURN_ALT", 50.0, mav.MAV_PARAM_TYPE_REAL32),
        ]

    def _boot_ms(self) -> int:
        return int((time.monotonic() - self.t0) * 1000) & 0xFFFFFFFF

    def _state(self, now_s: float):
        ang = self.phase + now_s * (0.18 + 0.02 * (self.sysid - 1))
        dlat = (self.orbit_radius_m * math.cos(ang)) / 111320.0
        dlon = (self.orbit_radius_m * math.sin(ang)) / (111320.0 * math.cos(math.radians(self.base_lat)))
        lat = self.base_lat + dlat
        lon = self.base_lon + dlon
        hdg = (math.degrees(ang) + 90.0) % 360.0
        spd = self.orbit_radius_m * 0.18
        vx = -spd * math.sin(ang)
        vy = spd * math.cos(ang)
        return lat, lon, hdg, vx, vy, spd

    def build_heartbeat(self) -> bytes:
        base_mode = (
            mav.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED
            | mav.MAV_MODE_FLAG_STABILIZE_ENABLED
            | mav.MAV_MODE_FLAG_GUIDED_ENABLED
            | mav.MAV_MODE_FLAG_AUTO_ENABLED
            | (mav.MAV_MODE_FLAG_SAFETY_ARMED if self.armed else 0)
        )
        return self.enc.heartbeat_encode(
            mav.MAV_TYPE_QUADROTOR,
            mav.MAV_AUTOPILOT_PX4,
            base_mode,
            self.custom_mode,
            mav.MAV_STATE_ACTIVE if self.armed else mav.MAV_STATE_STANDBY,
        ).pack(self.enc)

    def build_telemetry(self, now_s: float) -> list[bytes]:
        t_ms = self._boot_ms()
        lat, lon, hdg, vx, vy, spd = self._state(now_s)
        alt_msl_mm = int((self.ground_msl_m + self.alt_m) * 1000)
        alt_rel_mm = int(self.alt_m * 1000)
        roll = math.radians(4.0 * math.sin(now_s * 0.5 + self.sysid))
        pitch = math.radians(-2.5 + 1.5 * math.cos(now_s * 0.4 + self.sysid))
        yaw = math.radians(hdg if hdg <= 180.0 else hdg - 360.0)

        sensors = 0b00111111111111
        pkts = [
            self.enc.sys_status_encode(
                sensors, sensors, sensors, 350, self.voltage_mv, 1250, self.battery_pct, 0, 0, 0, 0, 0, 0
            ).pack(self.enc),
            self.enc.battery_status_encode(
                0,
                mav.MAV_BATTERY_FUNCTION_ALL,
                mav.MAV_BATTERY_TYPE_LIPO,
                2800,
                [self.voltage_mv // 6] * 6 + [65535] * 4,
                1250,
                420,
                -1,
                self.battery_pct,
                0,
                mav.MAV_BATTERY_CHARGE_STATE_OK,
                [0] * 4,
                0,
                0,
            ).pack(self.enc),
            self.enc.gps_raw_int_encode(
                int(now_s * 1e6), 3, int(lat * 1e7), int(lon * 1e7), alt_msl_mm, 80, 120, int(spd * 100), int(hdg * 100), 16
            ).pack(self.enc),
            self.enc.global_position_int_encode(
                t_ms, int(lat * 1e7), int(lon * 1e7), alt_msl_mm, alt_rel_mm, int(vx * 100), int(vy * 100), 0, int(hdg * 100)
            ).pack(self.enc),
            self.enc.attitude_encode(t_ms, roll, pitch, yaw, 0.0, 0.0, 0.0).pack(self.enc),
            self.enc.vfr_hud_encode(spd, spd, int(hdg), 48 if self.armed else 0, self.ground_msl_m + self.alt_m, 0.0).pack(self.enc),
            self.enc.vibration_encode(
                int(now_s * 1e6),
                4.2 + 0.6 * math.sin(now_s * 1.7 + self.sysid),
                5.1 + 0.5 * math.cos(now_s * 1.3 + self.sysid),
                6.4 + 0.7 * math.sin(now_s * 1.1 + self.sysid),
                0,
                0,
                0,
            ).pack(self.enc),
            self.enc.estimator_status_encode(
                int(now_s * 1e6),
                (
                    mav.ESTIMATOR_ATTITUDE
                    | mav.ESTIMATOR_VELOCITY_HORIZ
                    | mav.ESTIMATOR_VELOCITY_VERT
                    | mav.ESTIMATOR_POS_HORIZ_REL
                    | mav.ESTIMATOR_POS_HORIZ_ABS
                    | mav.ESTIMATOR_POS_VERT_ABS
                ),
                0.15,
                0.18,
                0.12,
                0.08,
                0.05,
                0.10,
                0.04,
                0.03,
            ).pack(self.enc),
            # Virtual TFmini Plus front LiDAR (cycles smoothly between 1.4 m and 12.0 m to verify 10 m show/hide threshold)
            self.enc.distance_sensor_encode(
                t_ms,
                10,     # min_distance (cm)
                1200,   # max_distance (cm)
                int(round((6.7 + 5.3 * math.sin(now_s * 0.45 + self.sysid)) * 100.0)),
                mav.MAV_DISTANCE_SENSOR_LASER,
                0,
                mav.MAV_SENSOR_ROTATION_NONE,
                0,
                0.06,
                0.06,
                [1.0, 0.0, 0.0, 0.0],
                95,
            ).pack(self.enc),
        ]
        return pkts

    def build_gimbal_heartbeat(self) -> bytes:
        return self.gimbal_enc.heartbeat_encode(
            mav.MAV_TYPE_GIMBAL, mav.MAV_AUTOPILOT_INVALID, 0, 0, mav.MAV_STATE_ACTIVE
        ).pack(self.gimbal_enc)

    def build_gimbal_manager_info(self) -> bytes:
        cap = (
            mav.GIMBAL_MANAGER_CAP_FLAGS_HAS_NEUTRAL
            | mav.GIMBAL_MANAGER_CAP_FLAGS_HAS_PITCH_AXIS
            | mav.GIMBAL_MANAGER_CAP_FLAGS_HAS_PITCH_FOLLOW
            | mav.GIMBAL_MANAGER_CAP_FLAGS_HAS_YAW_AXIS
            | mav.GIMBAL_MANAGER_CAP_FLAGS_HAS_YAW_FOLLOW
        )
        return self.gimbal_enc.gimbal_manager_information_encode(
            self._boot_ms(),
            cap,
            1,
            math.radians(-45.0),
            math.radians(45.0),
            math.radians(-90.0),
            math.radians(25.0),
            math.radians(-170.0),
            math.radians(170.0),
        ).pack(self.gimbal_enc)

    def build_gimbal_status(self, now_s: float) -> list[bytes]:
        t_ms = self._boot_ms()
        # Gentle pan/tilt sweep when idle
        p = math.radians(self.gimbal_pitch_deg + 4.0 * math.sin(now_s * 0.35))
        y = math.radians(self.gimbal_yaw_deg + 10.0 * math.sin(now_s * 0.25))
        cp, sp = math.cos(p * 0.5), math.sin(p * 0.5)
        cy, sy = math.cos(y * 0.5), math.sin(y * 0.5)
        q = [cp * cy, -sp * sy, sp * cy, cp * sy]
        flags = mav.GIMBAL_DEVICE_FLAGS_YAW_IN_VEHICLE_FRAME
        return [
            self.gimbal_enc.gimbal_manager_status_encode(
                t_ms, flags, 1, self.gimbal_primary_sysid, self.gimbal_primary_compid, 0, 0
            ).pack(self.gimbal_enc),
            self.gimbal_enc.gimbal_device_attitude_status_encode(
                0, 0, t_ms, flags, q, 0.0, 0.0, 0.0, 0, 0.0, 0.0, 1
            ).pack(self.gimbal_enc),
        ]

    def build_home(self) -> bytes:
        return self.enc.home_position_encode(
            int(self.base_lat * 1e7),
            int(self.base_lon * 1e7),
            int(self.ground_msl_m * 1000),
            0.0,
            0.0,
            0.0,
            [1.0, 0.0, 0.0, 0.0],
            0.0,
            0.0,
            0.0,
        ).pack(self.enc)

    def handle_incoming(self, data: bytes) -> list[bytes]:
        replies: list[bytes] = []
        for m in self.parser.parse_buffer(data) or []:
            mt = m.get_type()
            if mt == "BAD_DATA":
                continue
            ts = getattr(m, "target_system", 0)
            if ts not in (0, self.sysid):
                continue
            if mt == "PARAM_REQUEST_LIST":
                total = len(self.params)
                for idx, (name, val, ptype) in enumerate(self.params):
                    replies.append(
                        self.enc.param_value_encode(name.encode("ascii"), val, ptype, total, idx).pack(self.enc)
                    )
            elif mt == "PARAM_REQUEST_READ":
                pidx = int(getattr(m, "param_index", -1))
                pid = getattr(m, "param_id", b"")
                if isinstance(pid, bytes):
                    pid = pid.decode("ascii", "ignore").rstrip("\x00")
                for idx, (name, val, ptype) in enumerate(self.params):
                    if idx == pidx or name == pid:
                        replies.append(
                            self.enc.param_value_encode(name.encode("ascii"), val, ptype, len(self.params), idx).pack(self.enc)
                        )
                        break
            elif mt == "COMMAND_LONG":
                cmd = m.command
                if cmd == mav.MAV_CMD_COMPONENT_ARM_DISARM:
                    self.armed = m.param1 > 0.5
                    print(f"[Drone {self.sysid}] {'ARMED' if self.armed else 'DISARMED'}", flush=True)
                elif cmd == mav.MAV_CMD_REQUEST_MESSAGE and int(m.param1) == mav.MAVLINK_MSG_ID_HOME_POSITION:
                    replies.append(self.build_home())
                elif cmd == mav.MAV_CMD_REQUEST_MESSAGE and int(m.param1) == mav.MAVLINK_MSG_ID_AUTOPILOT_VERSION:
                    replies.append(
                        self.enc.autopilot_version_encode(
                            0, 0x010E0000, 0, 0, 0, b"\x00" * 8, b"\x00" * 8, b"\x00" * 8, 0, 0, 0, b"\x00" * 18
                        ).pack(self.enc)
                    )
                elif cmd == mav.MAV_CMD_REQUEST_MESSAGE and int(m.param1) == mav.MAVLINK_MSG_ID_GIMBAL_MANAGER_INFORMATION:
                    replies.append(self.build_gimbal_manager_info())
                elif cmd == mav.MAV_CMD_DO_GIMBAL_MANAGER_CONFIGURE:
                    if m.param1 != -2:
                        self.gimbal_primary_sysid = int(m.param1) if m.param1 >= 0 else m.get_srcSystem()
                    if m.param2 != -2:
                        self.gimbal_primary_compid = int(m.param2) if m.param2 >= 0 else m.get_srcComponent()
                elif cmd == mav.MAV_CMD_DO_GIMBAL_MANAGER_PITCHYAW:
                    if math.isfinite(m.param1):
                        self.gimbal_pitch_deg = max(-90.0, min(25.0, float(m.param1)))
                    if math.isfinite(m.param2):
                        self.gimbal_yaw_deg = max(-170.0, min(170.0, float(m.param2)))
                    print(f"[Drone {self.sysid}] GIMBAL P={self.gimbal_pitch_deg:.1f} Y={self.gimbal_yaw_deg:.1f}", flush=True)
                replies.append(
                    self.enc.command_ack_encode(cmd, mav.MAV_RESULT_ACCEPTED, 0, 0, m.get_srcSystem(), m.get_srcComponent()).pack(self.enc)
                )
            elif mt == "SET_MODE":
                self.custom_mode = int(m.custom_mode)
                print(f"[Drone {self.sysid}] SET_MODE custom_mode={self.custom_mode}", flush=True)
        return replies


def main() -> None:
    ap = argparse.ArgumentParser(description="Virtual ND401 MAVLink Drone Simulator")
    ap.add_argument("--target", default="127.0.0.1:14550", help="GCS UDP target host:port")
    ap.add_argument("--drones", type=int, default=1, choices=[1, 2, 3], help="Number of virtual drones (1..3)")
    ap.add_argument("--lat", type=float, default=37.1445, help="Center latitude")
    ap.add_argument("--lon", type=float, default=126.8135, help="Center longitude")
    args = ap.parse_args()

    host, port_s = args.target.rsplit(":", 1)
    target = (host, int(port_s))

    signal.signal(signal.SIGINT, _on_sig)
    signal.signal(signal.SIGTERM, _on_sig)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.setblocking(False)

    drones = [
        VirtualDrone(sysid=i + 1, base_lat=args.lat + i * 0.0008, base_lon=args.lon + i * 0.0008, orbit_radius_m=40.0 + i * 15.0)
        for i in range(args.drones)
    ]

    print(
        f"Virtual ND401 simulator started: {args.drones} drone(s) -> {target[0]}:{target[1]} "
        f"(center {args.lat:.4f}, {args.lon:.4f})",
        flush=True,
    )

    last_hb = 0.0
    last_telem = 0.0
    last_home = 0.0
    try:
        while not STOP:
            now = time.monotonic()
            # Read incoming commands from GD-GCS
            for _ in range(50):
                try:
                    data, addr = sock.recvfrom(4096)
                except BlockingIOError:
                    break
                except ConnectionResetError:
                    # Windows raises WSAECONNRESET (10054) on UDP recvfrom after ICMP Port Unreachable
                    continue
                except OSError as exc:
                    if getattr(exc, "winerror", None) == 10054:
                        continue
                    raise
                for d in drones:
                    for pkt in d.handle_incoming(data):
                        sock.sendto(pkt, addr)

            if now - last_hb >= 1.0:
                last_hb = now
                for d in drones:
                    sock.sendto(d.build_heartbeat(), target)
                    sock.sendto(d.build_gimbal_heartbeat(), target)
                    sock.sendto(d.build_gimbal_manager_info(), target)
            if now - last_telem >= 0.2:
                last_telem = now
                for d in drones:
                    for pkt in d.build_telemetry(now):
                        sock.sendto(pkt, target)
                    for pkt in d.build_gimbal_status(now):
                        sock.sendto(pkt, target)
            if now - last_home >= 5.0:
                last_home = now
                for d in drones:
                    sock.sendto(d.build_home(), target)
            time.sleep(0.02)
    finally:
        sock.close()
        print("Virtual ND401 simulator stopped.", flush=True)


if __name__ == "__main__":
    main()
