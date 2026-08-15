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
import sqlite3
import struct
import subprocess
import threading
import time
from http.client import HTTPConnection
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parent
STARTED = time.monotonic()
DASHBOARD_VERSION = "dashboard-1.5.7"
SERVICE_MANAGER_HOST = "127.0.0.1"
SERVICE_MANAGER_PORT = 8766
SERVICE_MANAGER_TOKEN = Path.home() / ".local/state/m3pro/services/service-token"
EYES_KIOSK = ROOT / "qml-eyes.sh"
HISTORY_WINDOW_SECONDS = 30 * 60
HISTORY_SAMPLE_SECONDS = 5
RAW_RETENTION_SECONDS = 30 * 24 * 60 * 60
SUMMARY_RETENTION_SECONDS = 3 * 365 * 24 * 60 * 60
HISTORY_DATABASE = Path(os.environ.get("M3_DASHBOARD_DB", ROOT / "data" / "telemetry.sqlite3"))
HISTORY_COLUMNS = (
    "timestamp", "battery_voltage", "battery_percent", "cpu_percent",
    "gpu_percent", "memory_percent", "temperature_c", "jetson_power_w",
)
EYES_LOCK = threading.Lock()
EYES_PROCESS: subprocess.Popen[str] | None = None


def eyes_kiosk_state() -> dict[str, bool]:
    """Return whether the GPU-only Eyes overlay is currently on screen."""
    global EYES_PROCESS
    with EYES_LOCK:
        if EYES_PROCESS is not None and EYES_PROCESS.poll() is not None:
            EYES_PROCESS = None
        return {"active": EYES_PROCESS is not None}


def open_eyes_kiosk() -> dict[str, bool]:
    """Launch the fixed GPU QML Eyes overlay; no browser input is executed."""
    global EYES_PROCESS
    with EYES_LOCK:
        if EYES_PROCESS is not None and EYES_PROCESS.poll() is None:
            return {"active": True}
        log = (ROOT / "data" / "qml-eyes.log").open("a", encoding="utf-8")
        EYES_PROCESS = subprocess.Popen(
            [str(EYES_KIOSK)], cwd=str(ROOT), stdout=log,
            stderr=subprocess.STDOUT, start_new_session=True, text=True,
        )
        log.close()
        return {"active": True}


def close_eyes_kiosk() -> dict[str, bool]:
    global EYES_PROCESS
    with EYES_LOCK:
        process = EYES_PROCESS
        EYES_PROCESS = None
    if process is not None and process.poll() is None:
        try: os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError: pass
    return {"active": False}


class HistoryBuffer:
    """Store live history in memory and, when configured, durable SQLite."""

    def __init__(
        self,
        window_seconds: int = HISTORY_WINDOW_SECONDS,
        database: Path | str | None = None,
        raw_retention_seconds: int = RAW_RETENTION_SECONDS,
        summary_retention_seconds: int = SUMMARY_RETENTION_SECONDS,
    ) -> None:
        self.window_seconds = window_seconds
        self.database = Path(database) if database else None
        self.raw_retention_seconds = raw_retention_seconds
        self.summary_retention_seconds = summary_retention_seconds
        self.samples: list[dict[str, object]] = []
        self.lock = threading.Lock()
        self.initialized = False
        self.database_available = False
        self.last_cleanup = 0

    def _connect(self) -> sqlite3.Connection:
        if self.database is None:
            raise sqlite3.OperationalError("SQLite history is not configured")
        connection = sqlite3.connect(self.database, timeout=3)
        connection.execute("PRAGMA busy_timeout=3000")
        return connection

    def _initialize(self) -> None:
        if self.initialized or self.database is None:
            return
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS telemetry_raw (
                    timestamp INTEGER PRIMARY KEY,
                    battery_voltage REAL, battery_percent REAL,
                    cpu_percent REAL, gpu_percent REAL, memory_percent REAL,
                    temperature_c REAL, jetson_power_w REAL
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS telemetry_hourly (
                    timestamp INTEGER PRIMARY KEY,
                    battery_voltage REAL, battery_percent REAL,
                    cpu_percent REAL, gpu_percent REAL, memory_percent REAL,
                    temperature_c REAL, jetson_power_w REAL,
                    sample_count INTEGER NOT NULL
                )"""
            )
        self.initialized = True
        self.database_available = True

    @staticmethod
    def _values(sample: dict[str, object]) -> tuple[object, ...]:
        return tuple(sample.get(column) for column in HISTORY_COLUMNS)

    def _compact(self, connection: sqlite3.Connection, timestamp: int) -> None:
        raw_cutoff = timestamp - self.raw_retention_seconds
        summary_cutoff = timestamp - self.summary_retention_seconds
        connection.execute(
            """INSERT INTO telemetry_hourly (
                   timestamp, battery_voltage, battery_percent, cpu_percent,
                   gpu_percent, memory_percent, temperature_c, jetson_power_w, sample_count
               )
               SELECT (timestamp / 3600) * 3600,
                      AVG(battery_voltage), AVG(battery_percent), AVG(cpu_percent),
                      AVG(gpu_percent), AVG(memory_percent), AVG(temperature_c),
                      AVG(jetson_power_w), COUNT(*)
               FROM telemetry_raw WHERE timestamp < ?
               GROUP BY (timestamp / 3600) * 3600
               ON CONFLICT(timestamp) DO UPDATE SET
                   battery_voltage=excluded.battery_voltage,
                   battery_percent=excluded.battery_percent,
                   cpu_percent=excluded.cpu_percent,
                   gpu_percent=excluded.gpu_percent,
                   memory_percent=excluded.memory_percent,
                   temperature_c=excluded.temperature_c,
                   jetson_power_w=excluded.jetson_power_w,
                   sample_count=excluded.sample_count""",
            (raw_cutoff,),
        )
        connection.execute("DELETE FROM telemetry_raw WHERE timestamp < ?", (raw_cutoff,))
        connection.execute("DELETE FROM telemetry_hourly WHERE timestamp < ?", (summary_cutoff,))
        self.last_cleanup = timestamp

    def _record_sqlite(self, sample: dict[str, object]) -> None:
        self._initialize()
        if self.database is None:
            return
        timestamp = int(sample["timestamp"])
        placeholders = ",".join("?" for _ in HISTORY_COLUMNS)
        with self._connect() as connection:
            connection.execute(
                f"INSERT OR REPLACE INTO telemetry_raw ({','.join(HISTORY_COLUMNS)}) VALUES ({placeholders})",
                self._values(sample),
            )
            if timestamp - self.last_cleanup >= 3600:
                self._compact(connection, timestamp)
        self.database_available = True

    def _sqlite_samples(self) -> list[dict[str, object]]:
        self._initialize()
        if self.database is None:
            return []
        cutoff = int(time.time()) - self.window_seconds
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT {','.join(HISTORY_COLUMNS)} FROM telemetry_raw WHERE timestamp >= ? ORDER BY timestamp",
                (cutoff,),
            ).fetchall()
        self.database_available = True
        return [dict(zip(HISTORY_COLUMNS, row)) for row in rows]

    def _sqlite_last_battery(self) -> dict[str, object] | None:
        self._initialize()
        if self.database is None:
            return None
        with self._connect() as connection:
            row = connection.execute(
                """SELECT timestamp, battery_voltage, battery_percent
                   FROM telemetry_raw
                   WHERE battery_voltage IS NOT NULL
                   ORDER BY timestamp DESC LIMIT 1"""
            ).fetchone()
        return dict(zip(("timestamp", "voltage", "percent"), row)) if row else None

    def record(self, payload: dict[str, object]) -> None:
        timestamp = int(payload.get("timestamp", time.time()))
        timestamp -= timestamp % HISTORY_SAMPLE_SECONDS
        system = payload.get("system", {})
        telemetry = payload.get("telemetry", {})
        tegra = system.get("tegrastats", {}) if isinstance(system, dict) else {}
        battery = telemetry.get("battery", {}) if isinstance(telemetry, dict) else {}
        memory_data = system.get("memory", {}) if isinstance(system, dict) else {}
        power = system.get("jetson_power", {}) if isinstance(system, dict) else {}
        temperatures = tegra.get("temperatures_c", {}) if isinstance(tegra, dict) else {}

        sample = {
            "timestamp": timestamp,
            "battery_voltage": battery.get("voltage") if battery.get("available") else None,
            "battery_percent": battery.get("percent") if battery.get("available") else None,
            "cpu_percent": tegra.get("cpu_percent", system.get("cpu_percent")) if isinstance(tegra, dict) else system.get("cpu_percent"),
            "gpu_percent": tegra.get("gpu_percent") if tegra.get("available") else None,
            "memory_percent": memory_data.get("percent") if isinstance(memory_data, dict) else None,
            "temperature_c": max(
                (float(value) for value in temperatures.values() if isinstance(value, (int, float))),
                default=system.get("temperature"),
            ),
            "jetson_power_w": power.get("power_w") if power.get("available") else None,
        }
        with self.lock:
            if self.samples and timestamp - int(self.samples[-1]["timestamp"]) < HISTORY_SAMPLE_SECONDS:
                self.samples[-1] = sample
            else:
                self.samples.append(sample)
            cutoff = timestamp - self.window_seconds
            while self.samples and int(self.samples[0]["timestamp"]) < cutoff:
                self.samples.pop(0)
            if self.database is not None:
                try:
                    self._record_sqlite(sample)
                except (OSError, sqlite3.Error):
                    self.database_available = False

    def snapshot(self) -> dict[str, object]:
        with self.lock:
            samples = [dict(sample) for sample in self.samples]
            last_battery = next(({
                "timestamp": sample.get("timestamp"),
                "voltage": sample.get("battery_voltage"),
                "percent": sample.get("battery_percent"),
            } for sample in reversed(samples) if sample.get("battery_voltage") is not None), None)
            if self.database is not None:
                try:
                    samples = self._sqlite_samples()
                    last_battery = self._sqlite_last_battery()
                except (OSError, sqlite3.Error):
                    self.database_available = False
            return {
                "window_seconds": self.window_seconds,
                "sample_seconds": HISTORY_SAMPLE_SECONDS,
                "storage": "sqlite" if self.database_available else "memory",
                "raw_retention_days": self.raw_retention_seconds // 86400,
                "summary_retention_days": self.summary_retention_seconds // 86400,
                "last_battery": last_battery,
                "samples": samples,
            }


HISTORY = HistoryBuffer(database=HISTORY_DATABASE)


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


def ros_summary(telemetry: dict[str, object] | None = None) -> dict[str, object]:
    telemetry = telemetry if isinstance(telemetry, dict) else robot_telemetry()
    graph = telemetry.get("ros_graph", {})
    graph = graph if isinstance(graph, dict) else {}
    updated = float(graph.get("updated", 0) or 0)
    fresh = time.time() - updated < 10
    return {
        "online": bool(fresh and graph.get("online")),
        "nodes": int(graph.get("nodes", 0)) if fresh else 0,
        "domain": os.environ.get("ROS_DOMAIN_ID", "30"),
    }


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
        "activity": {"state": "idle", "label": "READY", "sequence": 0, "until": 0},
        "events": {"sequence": 0, "values": []},
    }
    try:
        data = json.loads(Path("/tmp/m3-dashboard-telemetry.json").read_text(encoding="utf-8"))
        alive = float(data.get("collector_alive", 0))
        data["available"] = time.time() - alive < 3
        return data
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return default


def collect_measurements() -> dict[str, object]:
    """Collect the values persisted by the background sampler."""
    load = os.getloadavg()[0]
    cpu_count = os.cpu_count() or 1
    return {
        "system": {
            "temperature": cpu_temperature(),
            "cpu_percent": min(round(load / cpu_count * 100), 100),
            "memory": memory(),
            "jetson_power": ina3221_power(),
            "tegrastats": TEGRASTATS.snapshot(),
        },
        "telemetry": robot_telemetry(),
        "timestamp": int(time.time()),
    }


class MeasurementSampler:
    """Persist measurements on schedule, independently of dashboard clients."""

    def __init__(self, interval: float = HISTORY_SAMPLE_SECONDS, collector=None, history=None) -> None:
        self.interval = interval
        self.collector = collector or collect_measurements
        self.history = history or HISTORY
        self.latest: dict[str, object] | None = None
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None

    def sample_once(self) -> dict[str, object]:
        payload = self.collector()
        self.history.record(payload)
        with self.lock:
            self.latest = payload
        return payload

    def _run(self) -> None:
        while not self.stopping.is_set():
            started = time.monotonic()
            try:
                self.sample_once()
            except Exception as error:  # Keep collection alive after transient sensor errors.
                print(f"History sampler error: {error}", flush=True)
            elapsed = time.monotonic() - started
            self.stopping.wait(max(0.1, self.interval - elapsed))

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stopping.clear()
        self.thread = threading.Thread(target=self._run, name="history-sampler", daemon=True)
        self.thread.start()

    def snapshot(self) -> dict[str, object]:
        with self.lock:
            latest = dict(self.latest) if self.latest else None
        return latest or self.sample_once()

    def stop(self) -> None:
        self.stopping.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=max(2, self.interval + 1))


SAMPLER = MeasurementSampler()


def status() -> dict[str, object]:
    measurements = SAMPLER.snapshot()
    measurement_system = measurements.get("system", {})
    system = dict(measurement_system) if isinstance(measurement_system, dict) else {}
    disk = shutil.disk_usage("/")
    system.update({
        "disk_percent": round((disk.used / disk.total) * 100),
        "disk_free_gb": round(disk.free / 1024**3, 1),
        "uptime_seconds": int(float(read_text("/proc/uptime", "0").split()[0])),
    })
    telemetry = measurements.get("telemetry")
    if not isinstance(telemetry, dict):
        telemetry = robot_telemetry()
    return {
        "robot": {
            "name": "KruitbosRos",
            "platform": "Yahboom ROS 2 Robot",
            "serial": socket.gethostname().upper(),
            "software": read_text("/home/jetson/Version.txt", "Version unavailable"),
        },
        "system": system,
        "network": network_summary(),
        "ros": ros_summary(telemetry),
        "telemetry": telemetry,
        "server_uptime": int(time.monotonic() - STARTED),
        "timestamp": int(measurements.get("timestamp", time.time())),
    }


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self) -> None:
        route = self.path.split("?", 1)[0]
        if route == "/api/services" or (route.startswith("/api/services/") and route.endswith("/logs")):
            manager_path = "/v1/services" + route.removeprefix("/api/services")
            self.proxy_service_manager("GET", manager_path)
            return
        if route == "/api/frontend":
            self.proxy_service_manager("GET", "/v1/frontend")
            return
        if route == "/api/network/modes":
            self.proxy_service_manager("GET", "/v1/network/modes")
            return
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
        if route == "/api/history":
            payload = json.dumps(HISTORY.snapshot()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/eyes/state":
            payload = json.dumps(eyes_kiosk_state()).encode("utf-8")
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
                    graph = signature_data.get("ros_graph")
                    if isinstance(graph, dict):
                        signature_data["ros_graph"] = {key: value for key, value in graph.items() if key != "updated"}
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
        route = self.path.split("?", 1)[0]
        origin = self.headers.get("Origin", "")
        if origin and not re.fullmatch(r"http://(?:127\.0\.0\.1|localhost)(?::\d+)?", origin):
            self.send_error(403, "Cross-origin control request rejected")
            return
        if route.startswith("/api/services/") or route.startswith("/api/service-profiles/") or route in ("/api/service-stack/stop", "/api/frontend", "/api/network/modes"):
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                self.send_error(415, "Service controls require application/json")
                return
            manager_path = route.replace("/api/services", "/v1/services", 1)
            manager_path = manager_path.replace("/api/service-profiles", "/v1/profiles", 1)
            manager_path = manager_path.replace("/api/service-stack", "/v1/stack", 1)
            manager_path = manager_path.replace("/api/frontend", "/v1/frontend", 1)
            manager_path = manager_path.replace("/api/network/modes", "/v1/network/modes", 1)
            length = min(int(self.headers.get("Content-Length", "0")), 4096)
            self.proxy_service_manager("POST", manager_path, self.rfile.read(length))
            return
        if route in ("/api/eyes/open", "/api/eyes/close"):
            payload = json.dumps(open_eyes_kiosk() if route.endswith("/open") else close_eyes_kiosk()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/exit":
            payload = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

            def close_dashboard() -> None:
                """Stop the kiosk through its owner, after replying to WebKit.

                Window-manager close requests are not reliable while GNOME is
                showing the overview.  The service manager owns the GTK kiosk
                process, so it can terminate it deterministically and clean up
                its PID state at the same time.
                """
                connection: HTTPConnection | None = None
                try:
                    connection = HTTPConnection(
                        SERVICE_MANAGER_HOST, SERVICE_MANAGER_PORT, timeout=10
                    )
                    connection.request(
                        "POST",
                        "/v1/services/kiosk/stop",
                        body=b"{}",
                        headers={
                            "Content-Type": "application/json",
                            "X-M3-Service-Token": read_text(str(SERVICE_MANAGER_TOKEN)),
                        },
                    )
                    connection.getresponse().read()
                except (OSError, subprocess.TimeoutExpired):
                    # Keep a best-effort fallback for an older or unavailable
                    # service manager.  It is intentionally not the primary
                    # exit mechanism.
                    try:
                        subprocess.run(
                            ["/usr/bin/wmctrl", "-c", "KruitbosRos · Robot Overview"],
                            timeout=2,
                            check=False,
                        )
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                finally:
                    if connection is not None:
                        connection.close()

            threading.Timer(0.25, close_dashboard).start()
            return
        self.send_error(404)

    def proxy_service_manager(self, method: str, path: str, body: bytes | None = None) -> None:
        # Each child in a bundle deliberately gets up to five seconds for a
        # clean ROS process-group exit before escalation. Larger bundles stop
        # sequentially, so keep the localhost proxy window long enough to
        # report the actual result instead of a misleading timeout.
        connection = HTTPConnection(SERVICE_MANAGER_HOST, SERVICE_MANAGER_PORT, timeout=30)
        try:
            headers = {"X-M3-Service-Token": read_text(str(SERVICE_MANAGER_TOKEN))}
            if body is not None:
                headers["Content-Type"] = "application/json"
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            payload = response.read()
            self.send_response(response.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except OSError:
            payload = b'{"error":"Robot service manager is unavailable"}'
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        finally:
            connection.close()

    def log_message(self, fmt: str, *args: object) -> None:
        if self.path.startswith("/api/") and args and str(args[1]) == "200":
            return
        super().log_message(fmt, *args)


if __name__ == "__main__":
    port = int(os.environ.get("M3_DASHBOARD_PORT", "8765"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    TEGRASTATS.start()
    SAMPLER.start()

    def stop_server(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_server)
    print(f"KruitbosRos dashboard: http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        SAMPLER.stop()
        TEGRASTATS.stop()
        server.server_close()
