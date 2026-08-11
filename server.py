#!/usr/bin/env python3
"""Small, dependency-free status server for the M3 Pro dashboard."""

from __future__ import annotations

import json
import fcntl
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parent
STARTED = time.monotonic()
DASHBOARD_VERSION = "dashboard-1.4.53"


def read_text(path: str, default: str = "") -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return default


def cpu_temperature() -> float | None:
    values = []
    for item in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            value = float(item.read_text().strip())
            values.append(value / 1000 if value > 200 else value)
        except (OSError, TypeError, ValueError):
            continue
    return round(max(values), 1) if values else None


def memory() -> dict[str, float]:
    info: dict[str, int] = {}
    for line in read_text("/proc/meminfo").splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            try:
                info[key] = int(value.strip().split()[0]) * 1024
            except (IndexError, ValueError):
                pass
    total = info.get("MemTotal", 0)
    available = info.get("MemAvailable", 0)
    used = max(total - available, 0)
    return {
        "total_gb": round(total / 1024**3, 1),
        "used_gb": round(used / 1024**3, 1),
        "percent": round(used * 100 / total) if total else 0,
    }


def ina3221_power() -> dict[str, object]:
    """Read the INA3221 VDD_IN rail without assuming a fixed hwmon number."""
    for device in Path("/sys/class/hwmon").glob("hwmon*"):
        if read_text(str(device / "name")) != "ina3221":
            continue
        for label_path in device.glob("in*_label"):
            if read_text(str(label_path)).upper() != "VDD_IN":
                continue
            channel = label_path.stem[2:].split("_", 1)[0]
            try:
                millivolts = float(read_text(str(device / f"in{channel}_input")))
                milliamps = float(read_text(str(device / f"curr{channel}_input")))
            except ValueError:
                continue
            return {
                "available": True,
                "rail": "VDD_IN",
                "voltage_v": round(millivolts / 1000, 3),
                "current_ma": round(milliamps),
                "power_w": round(millivolts * milliamps / 1_000_000, 2),
            }
    return {"available": False, "rail": "VDD_IN", "voltage_v": None, "current_ma": None, "power_w": None}


def parse_tegrastats(line: str) -> dict[str, object]:
    result: dict[str, object] = {"available": bool(line), "raw": line}
    ram = re.search(r"RAM (\d+)/(\d+)MB", line)
    swap = re.search(r"SWAP (\d+)/(\d+)MB", line)
    gpu = re.search(r"GR3D_FREQ (\d+)%", line)
    cpu = re.search(r"CPU \[([^]]+)\]", line)
    if ram:
        result["ram"] = {"used_mb": int(ram.group(1)), "total_mb": int(ram.group(2))}
    if swap:
        result["swap"] = {"used_mb": int(swap.group(1)), "total_mb": int(swap.group(2))}
    if gpu:
        result["gpu_percent"] = int(gpu.group(1))
    cores = []
    if cpu:
        for index, item in enumerate(cpu.group(1).split(",")):
            match = re.search(r"(\d+)%@(\d+)", item.strip())
            cores.append({
                "core": index + 1,
                "percent": int(match.group(1)) if match else 0,
                "mhz": int(match.group(2)) if match else 0,
                "online": bool(match),
            })
    result["cpu_cores"] = cores
    online = [core["percent"] for core in cores if core["online"]]
    result["cpu_percent"] = round(sum(online) / len(online)) if online else 0
    result["temperatures_c"] = {
        name: round(float(value), 1)
        for name, value in re.findall(r"\b([a-zA-Z][a-zA-Z0-9_]*)@(-?\d+(?:\.\d+)?)C", line)
    }
    result["power_rails"] = {
        name: {"current_mw": int(current), "average_mw": int(average)}
        for name, current, average in re.findall(r"\b(VDD_[A-Z0-9_]+) (\d+)mW/(\d+)mW", line)
    }
    return result


class TegrastatsMonitor:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.latest: dict[str, object] = {"available": False}
        self.updated = 0.0
        self.process: subprocess.Popen[str] | None = None
        self.stopping = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._run, name="tegrastats-monitor", daemon=True).start()

    def _run(self) -> None:
        executable = shutil.which("tegrastats")
        if not executable:
            return
        while not self.stopping.is_set():
            try:
                self.process = subprocess.Popen(
                    [executable, "--interval", "1000"], stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, text=True, bufsize=1,
                )
                if self.process.stdout:
                    for line in self.process.stdout:
                        with self.lock:
                            self.latest = parse_tegrastats(line.strip())
                            self.updated = time.monotonic()
                        if self.stopping.is_set():
                            break
            except OSError:
                pass
            finally:
                if self.process and self.process.poll() is None:
                    self.process.terminate()
                self.process = None
            self.stopping.wait(2)

    def snapshot(self) -> dict[str, object]:
        with self.lock:
            data = dict(self.latest)
            data["available"] = bool(data.get("available")) and time.monotonic() - self.updated < 3
            return data

    def stop(self) -> None:
        self.stopping.set()
        if self.process and self.process.poll() is None:
            self.process.terminate()


TEGRASTATS = TegrastatsMonitor()


def ip_address() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "Offline"
    finally:
        sock.close()


def interface_ipv4(interface: str) -> str | None:
    """Return an interface IPv4 address using only the Python standard library."""
    sock: socket.socket | None = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        request = struct.pack("256s", interface[:15].encode("utf-8"))
        response = fcntl.ioctl(sock.fileno(), 0x8915, request)  # SIOCGIFADDR
        return socket.inet_ntoa(response[20:24])
    except OSError:
        pass
    finally:
        if sock:
            sock.close()
    executable = shutil.which("ip")
    if executable:
        try:
            result = subprocess.run(
                [executable, "-4", "-o", "addr", "show", "dev", interface],
                capture_output=True, text=True, timeout=0.4, check=False,
            )
            match = re.search(r"\binet\s+(\d+(?:\.\d+){3})/", result.stdout)
            if match:
                return match.group(1)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


def default_interface() -> str | None:
    for line in read_text("/proc/net/route").splitlines()[1:]:
        fields = line.split()
        if len(fields) < 4:
            continue
        try:
            if fields[1] == "00000000" and int(fields[3], 16) & 0x2:
                return fields[0]
        except ValueError:
            continue
    return None


def wireless_quality() -> dict[str, tuple[int | None, float | None]]:
    quality: dict[str, tuple[int | None, float | None]] = {}
    for line in read_text("/proc/net/wireless").splitlines()[2:]:
        if ":" not in line:
            continue
        interface, values = line.split(":", 1)
        fields = values.split()
        try:
            link = float(fields[1].rstrip("."))
            signal_dbm = float(fields[2].rstrip("."))
            quality[interface.strip()] = (round(max(0, min(link / 70 * 100, 100))), signal_dbm)
        except (IndexError, ValueError):
            quality[interface.strip()] = (None, None)
    return quality


def wifi_ssid(interface: str) -> str | None:
    executable = shutil.which("iwgetid")
    if executable:
        try:
            result = subprocess.run(
                [executable, interface, "--raw"], capture_output=True, text=True,
                timeout=0.4, check=False,
            )
            if result.stdout.strip():
                return result.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    executable = shutil.which("iw")
    if executable:
        try:
            result = subprocess.run(
                [executable, "dev", interface, "link"], capture_output=True,
                text=True, timeout=0.4, check=False,
            )
            match = re.search(r"^\s*SSID:\s*(.+)$", result.stdout, re.MULTILINE)
            if match:
                return match.group(1).strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


def network_summary() -> dict[str, object]:
    ignored_prefixes = ("veth", "docker", "br-", "virbr", "tun", "tap")
    interfaces = [
        item.name for item in Path("/sys/class/net").iterdir()
        if item.name != "lo" and not item.name.startswith(ignored_prefixes)
    ] if Path("/sys/class/net").exists() else []
    qualities = wireless_quality()
    wifi_interfaces = [
        name for name in interfaces
        if Path(f"/sys/class/net/{name}/wireless").exists() or name in qualities
    ]
    active = default_interface()
    if active not in interfaces:
        active = None
    if not active:
        active = next((name for name in interfaces if read_text(f"/sys/class/net/{name}/operstate") == "up"), None)
    active_ip = interface_ipv4(active) if active else None
    if not active_ip:
        for candidate in interfaces:
            if read_text(f"/sys/class/net/{candidate}/operstate") != "up":
                continue
            candidate_ip = interface_ipv4(candidate)
            if candidate_ip:
                active, active_ip = candidate, candidate_ip
                break
    wifi_interface = next((name for name in wifi_interfaces if read_text(f"/sys/class/net/{name}/operstate") == "up"), None)
    wifi_interface = wifi_interface or (wifi_interfaces[0] if wifi_interfaces else None)
    ssid = wifi_ssid(wifi_interface) if wifi_interface else None
    signal_percent, signal_dbm = qualities.get(wifi_interface or "", (None, None))
    wifi_ip = interface_ipv4(wifi_interface) if wifi_interface else None
    wifi_connected = bool(wifi_interface and read_text(f"/sys/class/net/{wifi_interface}/operstate") == "up" and (ssid or wifi_ip))
    try:
        speed_mbps = int(read_text(f"/sys/class/net/{active}/speed")) if active else None
        if speed_mbps <= 0:
            speed_mbps = None
    except ValueError:
        speed_mbps = None
    return {
        "online": bool(active and active_ip),
        "interface": active,
        "connection": "Wi-Fi" if active in wifi_interfaces else "Ethernet" if active else "Offline",
        "ip": active_ip or "Offline",
        "hostname": socket.gethostname(),
        "speed_mbps": speed_mbps,
        "wifi": {
            "available": bool(wifi_interface),
            "connected": wifi_connected,
            "interface": wifi_interface,
            "ssid": ssid,
            "ip": wifi_ip,
            "signal_percent": signal_percent,
            "signal_dbm": signal_dbm,
        },
    }


def ros_summary() -> dict[str, object]:
    env = os.environ.copy()
    env["ROS_DOMAIN_ID"] = env.get("ROS_DOMAIN_ID", "30")
    setup = "/opt/ros/humble/setup.bash"
    workspace = "/home/jetson/yahboomcar_ws/install/setup.bash"
    sources = f"source {setup} >/dev/null 2>&1"
    if Path(workspace).exists():
        sources += f"; source {workspace} >/dev/null 2>&1"
    try:
        result = subprocess.run(
            ["bash", "-lc", f"{sources}; ros2 node list 2>/dev/null"],
            capture_output=True,
            text=True,
            timeout=1.8,
            env=env,
            check=False,
        )
        nodes = [line for line in result.stdout.splitlines() if line.strip()]
        return {"online": bool(nodes), "nodes": len(nodes), "domain": env["ROS_DOMAIN_ID"]}
    except (OSError, subprocess.TimeoutExpired):
        return {"online": False, "nodes": 0, "domain": env["ROS_DOMAIN_ID"]}


def robot_telemetry() -> dict[str, object]:
    default: dict[str, object] = {
        "available": False,
        "joints": {"available": False, "values": []},
        "end_effector": {"available": False, "frame": "arm5"},
        "motion": {"available": False, "linear_mps": 0.0, "angular_dps": 0.0},
        "command": {"available": False, "sequence": 0, "received": 0, "active": False},
        "battery": {"available": False, "voltage": None, "percent": None, "estimated": True},
        "speech": {"available": False, "text": "", "speaking": False, "started": 0},
        "mood": {"available": False, "name": "default", "sequence": 0, "received": 0},
    }
    try:
        data = json.loads(Path("/tmp/m3-dashboard-telemetry.json").read_text(encoding="utf-8"))
        alive = float(data.get("collector_alive", 0))
        data["available"] = time.time() - alive < 3
        return data
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return default


def status() -> dict[str, object]:
    disk = shutil.disk_usage("/")
    load = os.getloadavg()[0]
    cpu_count = os.cpu_count() or 1
    return {
        "robot": {
            "name": "KruitbosRos",
            "platform": "Yahboom ROS 2 Robot",
            "serial": socket.gethostname().upper(),
            "software": read_text("/home/jetson/Version.txt", "Version unavailable"),
        },
        "system": {
            "temperature": cpu_temperature(),
            "cpu_percent": min(round(load / cpu_count * 100), 100),
            "memory": memory(),
            "disk_percent": round((disk.used / disk.total) * 100),
            "disk_free_gb": round(disk.free / 1024**3, 1),
            "uptime_seconds": int(float(read_text("/proc/uptime", "0").split()[0])),
            "jetson_power": ina3221_power(),
            "tegrastats": TEGRASTATS.snapshot(),
        },
        "network": network_summary(),
        "ros": ros_summary(),
        "telemetry": robot_telemetry(),
        "server_uptime": int(time.monotonic() - STARTED),
        "timestamp": int(time.time()),
    }


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self) -> None:
        route = self.path.split("?", 1)[0]
        if route == "/api/status":
            payload = json.dumps(status()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/telemetry":
            payload = json.dumps(robot_telemetry()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/telemetry/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            previous = ""
            try:
                for _ in range(300):
                    data = robot_telemetry()
                    signature_data = dict(data)
                    signature_data.pop("updated", None)
                    signature_data.pop("collector_alive", None)
                    signature = json.dumps(signature_data, sort_keys=True, separators=(",", ":"))
                    if signature != previous:
                        previous = signature
                        self.wfile.write(f"data: {json.dumps(data)}\n\n".encode("utf-8"))
                        self.wfile.flush()
                    time.sleep(1)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        if route == "/api/version":
            payload = DASHBOARD_VERSION.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        super().do_GET()

    def do_POST(self) -> None:
        if self.path.split("?", 1)[0] == "/api/exit":
            payload = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

            def close_dashboard() -> None:
                try:
                    subprocess.run(
                        ["/usr/bin/wmctrl", "-c", "KruitbosRos · Robot Overview"],
                        timeout=2,
                        check=False,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    pass

            threading.Timer(0.25, close_dashboard).start()
            return
        self.send_error(404)

    def log_message(self, fmt: str, *args: object) -> None:
        if self.path.startswith("/api/") and args and str(args[1]) == "200":
            return
        super().log_message(fmt, *args)


if __name__ == "__main__":
    port = int(os.environ.get("M3_DASHBOARD_PORT", "8765"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    TEGRASTATS.start()

    def stop_server(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_server)
    print(f"KruitbosRos dashboard: http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        TEGRASTATS.stop()
        server.server_close()
